"""为成功、业务拒绝、框架错误及意外异常分配统一请求编号。"""

import logging
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.api.common import ApiError
from app.domain.common import ErrorDetail, Failure

logger = logging.getLogger(__name__)  # 日志只记录追踪号和异常类型。


class RequestIdMiddleware:
    """在路由匹配前生成请求编号，防止客户端伪造或复用服务端标识。"""

    def __init__(self, app: ASGIApp) -> None:
        """保存后续 ASGI 应用，由中间件为每个 HTTP 请求分配追踪号。"""
        self.app = app  # 下一层应用

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """读取请求上下文，包装响应发送函数，保持接收函数不变。"""
        # 生命周期事件等非 HTTP 消息不需要请求头。
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = uuid4().hex
        scope.setdefault("state", {})["request_id"] = request_id

        async def send_with_id(message: dict) -> None:
            """只在发送响应头时写入一次请求标识。"""
            if message["type"] == "http.response.start":
                message.setdefault("headers", []).append((b"x-request-id", request_id.encode("ascii")))
                # 会话、预览源码和接口结果不进入浏览器或代理的持久缓存。
                if scope["path"].startswith("/api/"):
                    message["headers"].append((b"cache-control", b"no-store"))
            await send(message)

        await self.app(scope, receive, send_with_id)


def failure(request: Request, error: ApiError) -> JSONResponse:
    """只挑选可公开字段，避免回显提交的内容、凭据或本机路径。"""
    body = Failure(
        request_id=request.state.request_id,
        error=ErrorDetail(
            code=error.code,
            message=error.message,
            retryable=error.retryable,
            field=error.field,
        ),
    )
    return JSONResponse(status_code=error.status, content=body.model_dump(exclude_none=True))


def install_error_handlers(app: FastAPI) -> None:
    """统一注册入口，所有功能模块共用同一组错误码和响应结构。"""
    app.add_middleware(RequestIdMiddleware)
    app.add_exception_handler(ApiError, failure)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, exc: RequestValidationError) -> JSONResponse:
        """格式错误返回 400，字段校验失败返回 422，报告导出保留专用错误码。"""
        issue = exc.errors()[0]
        if issue["type"] == "json_invalid":
            return failure(request, ApiError(400, "INVALID_JSON", "请求体不是有效的 JSON"))

        # 只返回已知参数名，不回显未知字段的值。
        location = issue["loc"]
        field = ".".join(str(part) for part in location[1:])
        if location == ("query", "format"):
            return failure(request, ApiError(422, "FORMAT_INVALID", "格式仅支持 json 或 md", field=field))
        if location in (("body", "relative_path"), ("body", "module")):
            return failure(request, ApiError(
                422, "VALIDATION_ERROR", "请填写授权范围内的相对目录，不能使用绝对路径或上级目录", field=field,
            ))
        labels = {"issue":"问题描述", "query":"检索内容", "expected":"预期结果", "stack":"报错信息",
                  "ref":"分支、标签或提交号", "profile":"测试配置", "diff":"补丁内容", "reason":"重试原因",
                  "username":"用户名", "password":"密码", "truth_ref":"样本编号", "target":"发布目标"}
        label = labels.get(str(location[-1]), "提交内容")
        limit = issue.get("ctx", {}).get("max_length")
        if isinstance(limit, int):
            message = f"{label}过长，请缩短到 {limit} 个字符以内。"
        elif issue["type"] in {"missing", "string_too_short"}:
            message = f"{label}缺失或过短，请补充后重试。"
        else:
            message = f"{label}格式有误，请检查输入内容后重新提交。"
        return failure(request, ApiError(422, "VALIDATION_ERROR", message, field=field))

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
        """保留 405 的 Allow 等协议响应头，统一处理未知路径。"""
        messages = {
            404: ("NOT_FOUND", "请求的资源不存在"),
            405: ("METHOD_NOT_ALLOWED", "该接口不支持当前请求方法"),
        }
        code, message = messages.get(exc.status_code, ("HTTP_ERROR", "请求处理失败"))
        response = failure(request, ApiError(exc.status_code, code, message))
        if exc.headers:
            response.headers.update(exc.headers)
        return response

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        """外层服务器错误处理器直接发送响应，需要补写追踪头。"""
        logger.error("服务异常 request_id=%s type=%s", request.state.request_id, type(exc).__name__)
        response = failure(request, ApiError(500, "INTERNAL_ERROR", "服务未能完成操作，请先刷新查看当前状态。如果仍失败，请保留请求编号以便排查。"))
        response.headers["X-Request-Id"] = request.state.request_id
        return response
