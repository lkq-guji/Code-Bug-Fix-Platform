"""运行制品与逐节点结果的持久化辅助。

数据库只保存元数据和摘要；差异、JUnit、脱敏日志放在受控制品根目录。
写入使用临时文件、摘要核对和原子改名，数据库短事务提交后不持有测试锁。
"""

from __future__ import annotations

import json
import os
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path, PurePosixPath
from collections.abc import Callable

from app.runner.contracts import BaselineNode, ValidationResult
from app.runner.errors import RunnerError
from app.runner.runtime import RunnerRuntime
from app.storage import connect


def utc_now() -> str:
    """统一使用带 Z 的 UTC ISO 8601 时间。"""
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def content_sha256(content: bytes) -> str:
    """返回原始字节的十六进制摘要。"""
    return sha256(content).hexdigest()


def _relative_parts(relative_path: str) -> tuple[str, ...]:
    """校验数据库或调用方提供的制品相对路径，禁止绝对路径与上级目录。"""
    if not relative_path or "\\" in relative_path or "\x00" in relative_path:
        raise RunnerError("ARTIFACT_INVALID", "制品相对路径格式不安全")
    pure = PurePosixPath(relative_path)
    if pure.is_absolute() or any(part in {"", ".", ".."} for part in pure.parts):
        raise RunnerError("ARTIFACT_INVALID", "制品相对路径越出受控目录")
    return pure.parts


def artifact_path(runtime: RunnerRuntime, relative_path: str) -> Path:
    """把登记的制品相对路径解析到当前运行时的制品根目录。"""
    root = runtime.artifact_root.resolve()
    candidate = root.joinpath(*_relative_parts(relative_path)).resolve()
    if not candidate.is_relative_to(root):
        raise RunnerError("ARTIFACT_INVALID", "制品相对路径越出受控目录")
    return candidate


def write_artifact(runtime: RunnerRuntime, relative_path: str, content: bytes) -> str:
    """原子写入库外制品并返回摘要；目标已存在且摘要一致时直接复用。"""
    destination = artifact_path(runtime, relative_path)
    digest = content_sha256(content)
    if destination.exists():
        if destination.is_file() and content_sha256(destination.read_bytes()) == digest:
            return digest
        raise RunnerError("ARTIFACT_CONFLICT", "同一路径已存在内容不同的制品")
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = destination.with_name(f".{destination.name}.{uuid.uuid4().hex}.tmp")
        temporary.write_bytes(content)
        os.replace(temporary, destination)
    except OSError as exc:
        raise RunnerError("ARTIFACT_WRITE_FAILED", "无法保存运行制品") from exc
    return digest


def persist_validation(
    db: sqlite3.Connection,
    runtime: RunnerRuntime,
    attempt_id: str,
    result: ValidationResult,
    diff: str,
) -> str:
    """保存通过校验的原始差异，并把补丁编号与检查记录绑定到当前轮次。

    只有 `passed=True` 且摘要吻合的结果才能调用。制品编号由校验器生成，
    同一轮次重复登记同一制品保持幂等；调用方负责补丁生成和任务状态的其他字段。
    """
    if not result.passed or result.patch_id is None:
        raise RunnerError("PATCH_NOT_VALIDATED", "只有全部检查通过的补丁才能登记制品")
    raw = diff.encode("utf-8", "surrogatepass")
    if content_sha256(raw) != result.sha256:
        raise RunnerError("DIGEST_MISMATCH", "补丁正文与校验结论摘要不一致")
    attempt = db.execute("SELECT patch_id, status FROM attempts WHERE attempt_id=?", (attempt_id,)).fetchone()
    if attempt is None:
        raise RunnerError("ATTEMPT_UNKNOWN", "找不到对应修复轮次")
    if attempt["patch_id"] not in {None, result.patch_id}:
        raise RunnerError("PATCH_CONFLICT", "当前轮次已绑定另一份补丁")

    relative = f"patches/{attempt_id}/{result.patch_id}.diff"
    digest = write_artifact(runtime, relative, raw)
    checks = [item.model_dump(mode="json") for item in result.checks]
    try:
        with db:
            existing = db.execute("SELECT * FROM artifacts WHERE artifact_id=?", (result.patch_id,)).fetchone()
            if existing is None:
                db.execute(
                    """
                    INSERT INTO artifacts(artifact_id, attempt_id, run_id, kind, relative_path, sha256, created_at)
                    VALUES (?, ?, NULL, 'diff', ?, ?, ?)
                    """,
                    (result.patch_id, attempt_id, relative, digest, utc_now()),
                )
            elif (
                existing["attempt_id"] != attempt_id
                or existing["kind"] != "diff"
                or existing["relative_path"] != relative
                or existing["sha256"] != digest
            ):
                raise RunnerError("PATCH_CONFLICT", "补丁编号已被其他制品占用")
            elif (
                attempt["patch_id"] == result.patch_id
                and attempt["status"] in {"validated", "testing", "passed", "failed"}
            ):
                # 同一轮次重放登记不把已进入测试或已终结的轮次重置为 validated。
                return result.patch_id
            updated = db.execute(
                """
                UPDATE attempts SET patch_id=?, checks=?, status='validated'
                WHERE attempt_id=? AND (patch_id IS NULL OR patch_id=?)
                """,
                (result.patch_id, json.dumps(checks, ensure_ascii=False, separators=(",", ":")),
                 attempt_id, result.patch_id),
            )
            if updated.rowcount != 1:
                raise RunnerError("PATCH_CONFLICT", "轮次状态已变化，无法登记补丁")
    except sqlite3.IntegrityError as exc:
        raise RunnerError("PATCH_CONFLICT", "补丁制品登记与数据库约束冲突") from exc
    return result.patch_id


def replace_run_result(
    db: sqlite3.Connection,
    run_id: str,
    *,
    status: str,
    elapsed_ms: int | None,
    exit_code: int | None,
    nodes: list[BaselineNode],
    after_update: Callable[[sqlite3.Connection], None] | None = None,
) -> bool:
    """仅当运行仍为 running 时原子替换终态和逐节点结果，防止迟到写覆盖取消。"""
    try:
        with db:
            updated = db.execute(
                "UPDATE runs SET status=?, elapsed_ms=?, exit_code=? WHERE run_id=? AND status='running'",
                (status, elapsed_ms, exit_code, run_id),
            )
            if updated.rowcount != 1:
                return False
            if nodes:
                db.executemany(
                    "INSERT INTO test_nodes(run_id,node_id,outcome,duration_ms,reason) VALUES (?,?,?,?,?)",
                    [(run_id, node.node_id, node.outcome, node.duration_ms, node.reason) for node in nodes],
                )
            if after_update is not None:
                after_update(db)
    except sqlite3.IntegrityError as exc:
        raise RunnerError("RESULT_WRITE_FAILED", "运行结果写入违反数据库约束") from exc
    return True


def recover_interrupted(runtime: RunnerRuntime) -> list[str]:
    """应用启动时把上次进程遗留的 queued/running 标为 interrupted。"""
    with closing(connect(runtime.db_path)) as db, db:
        rows = db.execute("SELECT run_id FROM runs WHERE status IN ('queued','running') ORDER BY rowid").fetchall()
        identifiers = [row["run_id"] for row in rows]
        if identifiers:
            db.execute("UPDATE runs SET status='interrupted', exit_code=NULL WHERE status IN ('queued','running')")
    return identifiers


def save_outcome_flags(runtime: RunnerRuntime, run_id: str, status: str, flags: tuple[str, ...]) -> None:
    """把失败分类保存在库外内部元数据中，API 只返回稳定代码，不回显日志原文。"""
    path = runtime.data_dir / "outcomes" / f"{run_id}.json"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        temporary.write_text(
            json.dumps({"run_id": run_id, "status": status, "flags": list(flags)}, ensure_ascii=False),
            encoding="utf-8",
        )
        os.replace(temporary, path)
    except OSError:
        pass


def load_outcome_flags(runtime: RunnerRuntime, run_id: str) -> tuple[str, ...]:
    """读取失败分类；缺失时返回空元组，基本状态仍由数据库给出。"""
    path = runtime.data_dir / "outcomes" / f"{run_id}.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return ()
    flags = payload.get("flags") if isinstance(payload, dict) else None
    return tuple(item for item in flags if isinstance(item, str)) if isinstance(flags, list) else ()
