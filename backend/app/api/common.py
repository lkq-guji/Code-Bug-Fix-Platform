"""共享路由契约，集中约定请求头、错误响应和模块归属。"""

import sqlite3
from collections.abc import Iterator
from contextlib import closing
from typing import Annotated, Literal, NoReturn

from fastapi import Header, Request

from app.domain.common import Failure, Payload, Success
from app.storage import connect

# 写请求在业务层以用户、动作、资源和此键联合去重。
IdempotencyKey = Annotated[
    str, Header(alias="Idempotency-Key", min_length=8, max_length=96, pattern=r"^\S+$",
                description="同一操作重试时复用此键，长度 8～96 个字符")
]

# 统一错误模型覆盖框架默认的校验响应，保证 OpenAPI 与实际 HTTP 结构一致。
ERROR_RESPONSES = {
    code: {"model": Failure, "description": description}
    for code, description in {
        400: "请求格式错误",
        401: "需要登录",
        403: "禁止访问",
        404: "资源不可见或不存在",
        409: "版本或操作冲突",
        422: "参数校验失败",
        429: "请求频率过高",
        500: "服务内部异常",
        501: "业务模块尚未接入",
        503: "服务暂不可用",
    }.items()
}


class ApiError(Exception):
    """业务代码显式给出可公开的错误码和消息，禁止直接透传底层异常。"""

    def __init__(
        self, status: int, code: str, message: str, *, field: str | None = None,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.status = status  # HTTP 状态
        self.code = code  # 业务错误码
        self.message = message  # 脱敏提示
        self.field = field  # 参数错误位置
        self.retryable = retryable  # 是否适合重试


def get_db(request: Request) -> Iterator[sqlite3.Connection]:
    """每次请求独立连接。调用方使用 with db 完成短事务，退出请求后释放连接。"""
    try:
        connection = connect(request.app.state.settings.db_path)
    except sqlite3.DatabaseError as exc:
        raise ApiError(503, "DATABASE_UNAVAILABLE", "数据库连接暂不可用", retryable=True) from exc
    with closing(connection) as db:
        yield db


def success(request: Request, data: Payload) -> Success[Payload]:
    """用中间件生成的追踪编号包装已校验的业务数据。"""
    return Success(request_id=request.state.request_id, data=data)


def reserved(owner: Literal["core", "runner"]) -> dict[str, str]:
    """为联调页标出负责人和实现阶段，接入真实服务时更新阶段。"""
    return {"x-owner": owner, "x-stage": "reserved"}


def implemented(owner: Literal["core", "runner"]) -> dict[str, str]:
    """业务路由接入真实持久化或执行逻辑后更新联调页的阶段标识。"""
    return {"x-owner": owner, "x-stage": "implemented"}


def pending() -> NoReturn:
    """未接入业务时禁止写入数据或返回模拟成功。"""
    raise ApiError(501, "NOT_IMPLEMENTED", "接口契约已登记，业务模块待接入")
