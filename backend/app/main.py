"""本机 FastAPI 入口，负责数据库生命周期、健康检查与统一路由注册。"""

import sqlite3
from contextlib import asynccontextmanager
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, FastAPI, Request
from pydantic import Field

from app import __version__
from app.api import core, reports, runs, sessions
from app.api.common import ERROR_RESPONSES, ApiError, get_db, success
from app.api.errors import install_error_handlers
from app.config import Settings, TestProfile
from app.domain.common import Contract, Success
from app.runner.runtime import RunnerRuntime
from app.runner.service import recover_runtime
from app.storage import initialize_database, schema_status


class HealthStatus(Contract):
    """仅展示应用与数据库的状态，隐藏本地文件位置。"""

    status: Literal["ok"] = Field(description="应用是否可用")
    version: str = Field(description="平台版本")
    database: Literal["ok"] = Field(description="SQLite 表结构是否符合预期")
    schema_version: int = Field(description="PRAGMA user_version 版本")
    table_count: int = Field(description="实际业务表数")


def health(request: Request, db: Annotated[sqlite3.Connection, Depends(get_db)]) -> Success[HealthStatus]:
    """通过请求级连接检查实际库，数据库结构变化后刷新页面即可发现。"""
    try:
        version, table_count = schema_status(db)
    except sqlite3.DatabaseError as exc:
        raise ApiError(503, "DATABASE_UNAVAILABLE", "请检查数据库连接和结构版本") from exc
    return success(request, HealthStatus(
        status="ok", version=__version__, database="ok", schema_version=version, table_count=table_count,
    ))


def create_app(settings: Settings | None = None, runner: RunnerRuntime | None = None) -> FastAPI:
    """注入独立配置可在临时数据库运行同一入口，导入模块不会写入磁盘。"""
    config = settings or Settings()

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        """首次启动建表，后续启动只校验现有结构。"""
        initialize_database(application.state.settings.db_path)
        recover_runtime(application.state.runner)
        from app.agent.workflow import recover
        recover(application.state.settings.db_path)
        try:
            yield
        finally:
            application.state.runner.shutdown(wait=True)

    application = FastAPI(
        title="真实仓库智能缺陷定位与修复平台",
        version=__version__,
        description="登记 Git 快照、检索跨文件定义、分析调用与预览缺陷定位。正式任务需真实基线。人工审批后发布。",
        lifespan=lifespan,
    )
    application.state.settings = config
    application.state.runner = runner or RunnerRuntime.from_settings(config)
    # 自动模式仅复用本机已授权的 pytest 解释器和仓库根。
    runtime = application.state.runner
    if config.local_workspace and "pytest" in runtime.config.profiles:
        generic = runtime.config.profiles["pytest"]
        config.profiles = dict(config.profiles)
        for name, label in (("auto_checks", "自动生成的检查"), ("auto_tests", "自动发现的项目测试")):
            config.profiles[name] = TestProfile(label=label, tests="tests", entry=name)
            runtime.config.profiles[name] = generic.model_copy(update={"pytest_args": ("-q", name)})
    application.state.sessions = sessions.Sessions()  # 测试与本机服务互不共享登录态。
    install_error_handlers(application)

    # 健康检查与业务使用同一版本前缀，业务响应模型自动进入 OpenAPI。
    router = APIRouter(prefix="/api/v1")
    router.add_api_route(
        "/health", health, methods=["GET"], operation_id="health",
        tags=["工程状态"], summary="检查应用与数据库",
        responses={code: ERROR_RESPONSES[code] for code in (500, 503)},
    )
    for module in (sessions, core, runs, reports):
        router.include_router(module.router, responses=ERROR_RESPONSES)
    application.include_router(router)
    return application


# 支持 uvicorn app.main:app 和 python -m app 两种启动方式。
app = create_app()
