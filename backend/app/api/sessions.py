"""本机登录、会话恢复与写操作保护。服务重启后旧会话自然失效。"""

import secrets
import threading
from dataclasses import dataclass
from time import monotonic
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from pydantic import Field

from app.accounts import Credentials, Role, add_account, read_accounts
from app.api.common import ApiError, success
from app.domain.common import Contract, Success

router = APIRouter(prefix="/sessions", tags=["本机会话"])
COOKIE = "platform_session"  # 仅传给本机 API，脚本无法读取。
IDLE_SECONDS = 30 * 60  # 连续 30 分钟无操作即失效。
# 令牌由 identity 统一校验，缺少时应返回 403。给 OpenAPI 补全实际的必填头。
CSRF_HEADER = "X-CSRF-Token"
WRITE_HEADERS = {"parameters": [{
    "name": CSRF_HEADER, "in": "header", "required": True, "schema": {"type": "string"},
    "description": "使用当前会话返回的 csrf_token",
}]}


class SessionInfo(Contract):
    """页面据此显示角色和授权根，写请求将防伪串放入请求头。"""

    username: str = Field(description="本机用户名")
    role: Role = Field(description="角色")
    roots: list[str] = Field(description="可用的仓库根别名")
    csrf_token: str = Field(description="随本次登录生成的请求防伪串")


class SetupState(Contract):
    """仅说明是否需要建号和当前浏览器是否已登录，不公开账户清单。"""

    needs_setup: bool = Field(description="本机尚无账户配置")
    signed_in: bool = Field(description="当前 Cookie 对应的会话仍有效")


@dataclass
class Login:
    """进程内的登录记录，空闲时间用单调时钟计算。"""

    user: SessionInfo  # 已验证的用户和权限
    touched: float  # 上次操作时间，单位为秒


class Sessions:
    """本机单进程会话池，线程池并发访问时串行更新记录。"""

    def __init__(self):
        """记录只保留在当前进程内，锁保护并发登录、续期和注销。"""
        self.logins: dict[str, Login] = {}
        self.lock = threading.Lock()

    def open(self, user: SessionInfo, old: str | None) -> str:
        """登录时替换原会话并清理过期记录。"""
        token = secrets.token_urlsafe(32)
        now = monotonic()
        with self.lock:
            self.logins = {k: v for k, v in self.logins.items()
                           if k != old and now - v.touched < IDLE_SECONDS}
            self.logins[token] = Login(user, now)
        return token

    def current(self, token: str) -> SessionInfo | None:
        """有效请求续期。首次访问、无效标识和超时均视为未登录。"""
        now = monotonic()
        with self.lock:
            login = self.logins.get(token)
            if login is None or now - login.touched >= IDLE_SECONDS:
                self.logins.pop(token, None)
                return None
            login.touched = now
            return login.user

    def close(self, token: str) -> None:
        """注销时先撤销服务端记录，复制的旧 Cookie 也不能再用。"""
        with self.lock:
            self.logins.pop(token, None)


def check_origin(request: Request) -> None:
    """本机页面通过 Vite 同源代理访问。拒绝外站表单及未知主机。"""
    if request.url.hostname not in {"127.0.0.1", "localhost", "::1"}:
        raise ApiError(403, "ORIGIN_DENIED", "请从本机地址访问平台")
    origin = request.headers.get("origin")
    if origin or request.method not in ("GET", "HEAD"):
        if origin != f"{request.url.scheme}://{request.url.netloc}":
            raise ApiError(403, "ORIGIN_DENIED", "请求来源与平台地址不一致")


def identity(request: Request) -> SessionInfo:
    """读取登录态，写操作额外要求本次登录签发的防伪串。"""
    check_origin(request)
    user = request.app.state.sessions.current(request.cookies.get(COOKIE, ""))
    if user is None:
        raise ApiError(401, "LOGIN_REQUIRED", "请重新登录本机账户")
    if request.method not in ("GET", "HEAD"):
        supplied = request.headers.get(CSRF_HEADER, "")
        if not secrets.compare_digest(supplied.encode(), user.csrf_token.encode()):
            raise ApiError(403, "CSRF_INVALID", "请求防伪令牌无效，请刷新页面")
    return user


User = Annotated[SessionInfo, Depends(identity)]  # 所有快照读取都需要登录。


def maintain(user: User) -> SessionInfo:
    """评测员可查看已授权结果，只有维护者能发起登记和冻结。"""
    if user.role != "maintainer":
        raise ApiError(403, "ROLE_DENIED", "此操作需要维护者权限")
    return user


Maintainer = Annotated[SessionInfo, Depends(maintain)]


@router.get("/setup", summary="查询首次使用状态")
def setup_state(request: Request) -> Success[SetupState]:
    """前端据此切换首次建号与普通登录表单。"""
    check_origin(request)
    session = request.app.state.sessions.current(request.cookies.get(COOKIE, ""))
    return success(request, SetupState(
        needs_setup=not request.app.state.settings.accounts_path.exists(), signed_in=session is not None,
    ))


def sign_in(request: Request, response: Response, body: Credentials, *, setup=False) -> Success[SessionInfo]:
    """验证本地凭据。账户文件异常时保留原文件，不允许重新建立首个账号。"""
    check_origin(request)
    settings = request.app.state.settings
    try:
        if setup:
            add_account(settings, body, "maintainer", list(settings.roots), first=True)
        account = read_accounts(settings.accounts_path).get(body.username)
    except FileExistsError as exc:
        raise ApiError(409, "ALREADY_CONFIGURED", "本机已完成初始化，请登录") from exc
    except (OSError, ValueError, AttributeError) as exc:
        raise ApiError(503, "ACCOUNTS_UNAVAILABLE", "请检查本机账户配置及文件权限") from exc
    if not account or not account.accepts(body.password):
        raise ApiError(401, "LOGIN_FAILED", "用户名或口令不正确")
    info = SessionInfo(
        username=body.username, role=account.role, csrf_token=secrets.token_urlsafe(32),
        roots=[key for key in account.roots if key in settings.roots],
    )
    return issue_session(request, response, info)


def issue_session(request: Request, response: Response, info: SessionInfo) -> Success[SessionInfo]:
    sid = request.app.state.sessions.open(info, request.cookies.get(COOKIE))
    response.set_cookie(COOKIE, sid, httponly=True, samesite="strict",
                        path="/api/v1", secure=request.url.scheme == "https")
    return success(request, info)


@router.post("/local", summary="打开本机单人工作区")
def local_workspace(request: Request, response: Response) -> Success[SessionInfo]:
    """仅供显式启用的单人服务使用。复用已有会话，避免新标签页使旧页面失效。"""
    check_origin(request)
    settings = request.app.state.settings
    if not settings.local_workspace or not request.client or request.client.host not in {"127.0.0.1", "::1"}:
        raise ApiError(403, "LOCAL_DISABLED", "请在本机 backend 目录通过 python -m app 启动单人工作区")
    user = request.app.state.sessions.current(request.cookies.get(COOKIE, ""))
    if user:
        return success(request, user)
    return issue_session(request, response, SessionInfo(
        username="local", role="maintainer", roots=list(settings.roots), csrf_token=secrets.token_urlsafe(32),
    ))


@router.post("/setup", summary="首次创建本机维护者")
def setup(request: Request, response: Response, body: Credentials) -> Success[SessionInfo]:
    """只在账户文件尚不存在时开放一次。"""
    return sign_in(request, response, body, setup=True)


@router.post("", summary="登录")
def login(request: Request, response: Response, body: Credentials) -> Success[SessionInfo]:
    """登录成功后浏览器保存 HttpOnly 会话 Cookie。"""
    return sign_in(request, response, body)


@router.get("/current", summary="恢复会话")
def current(request: Request, user: User) -> Success[SessionInfo]:
    """刷新页面后重新获取可用角色和防伪串。"""
    return success(request, user)


@router.delete("/current", status_code=204, summary="注销", openapi_extra=WRITE_HEADERS)
def logout(request: Request, user: User) -> Response:
    """注销不返回 JSON 正文，Cookie 使用原路径清除。"""
    request.app.state.sessions.close(request.cookies[COOKIE])
    response = Response(status_code=204)
    response.delete_cookie(COOKIE, path="/api/v1", httponly=True, samesite="strict")
    return response
