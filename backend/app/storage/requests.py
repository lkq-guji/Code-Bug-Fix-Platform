"""按用户、动作、资源和请求键记录首次受理结果，供两个模块共用。"""

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from hashlib import sha256

from app.api.common import ApiError
from app.domain.common import Contract


@dataclass(frozen=True)
class WriteKey:
    """只保存请求摘要和资源编号，避免将路径等业务正文重复写入去重表。"""

    actor: str  # 当前登录者
    action: str  # 操作名和资源标识组合
    key: str  # 客户端为同一次业务提交保留的键
    digest: str  # 由后端对已校验的请求体计算

    @classmethod
    def build(cls, actor: str, action: str, key: str, payload: Contract) -> "WriteKey":
        """Pydantic 按字段定义顺序输出，JSON 字段顺序变化不会被误判为冲突。"""
        digest = sha256(payload.model_dump_json().encode("utf-8")).hexdigest()
        return cls(actor, action, key, digest)

    def lookup(self, db: sqlite3.Connection) -> str | None:
        """优先查询历史结果，避免重试时把已移动的分支重复登记。"""
        row = db.execute(
            "SELECT payload_hash, result_ref FROM request_keys "
            "WHERE actor=? AND action=? AND request_key=?", (self.actor, self.action, self.key),
        ).fetchone()
        if row is None:
            return None
        if row["payload_hash"] != self.digest:
            raise ApiError(409, "KEY_REUSED", "同一请求键已经用于其他内容，请重新提交")
        return row["result_ref"]

    def record(self, db: sqlite3.Connection, save: Callable[[], str]) -> str:
        """写锁内再次核对，并将业务记录和幂等结果放在同一事务中。"""
        with db:
            db.execute("BEGIN IMMEDIATE")
            previous = self.lookup(db)
            if previous is not None:
                return previous
            result = save()  # 只执行短 SQL，Git 读取和解析已在事务外完成。
            db.execute(
                "INSERT INTO request_keys(actor,action,request_key,payload_hash,result_ref) VALUES (?,?,?,?,?)",
                (self.actor, self.action, self.key, self.digest, result),
            )
            return result
