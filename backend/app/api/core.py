"""仓库与修复路由。单文件结构预览独立于正式索引。"""

import sqlite3
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from app.api.common import ApiError, IdempotencyKey, get_db, pending, reserved, success
from app.api.sessions import WRITE_HEADERS, Maintainer, User
from app.domain import core
from app.domain.common import Identifier, Success
from app.domain.workspace import FilePreview, IndexProgress, Preview, RepositoryView, ScopeHandoff, Workspace
from app.indexing.workspace import WorkspaceService
from app.storage.requests import WriteKey

router = APIRouter(tags=["仓库与修复"])  # 前缀由主应用统一指定。
metadata = reserved("core")  # 供联调工作台识别分工。
active = {"x-owner": "core", "x-stage": "active"}
partial = {"x-owner": "core", "x-stage": "partial"}


def workspace(request: Request, user: User, db: Annotated[sqlite3.Connection, Depends(get_db)]) -> WorkspaceService:
    """每次按当前登录者与当前请求连接创建服务。"""
    return WorkspaceService(db, request.app.state.settings, user.roots)


Service = Annotated[WorkspaceService, Depends(workspace)]


@router.get("/workspace", summary="列出可用的快照和模块")
def home(request: Request, service: Service) -> Success[Workspace]:
    """已授权的快照可直接重开，浏览器不会收到本机根路径。"""
    return success(request, service.home())


@router.get("/repositories/{repo_id}", summary="查看快照和可选模块")
def describe_repository(request: Request, service: Service, repo_id: Identifier) -> Success[RepositoryView]:
    """只在上次登记的固定提交中统计文件和候选模块。"""
    return success(request, service.describe(repo_id))


@router.post("/repositories", operation_id="api_01", summary="登记仓库", status_code=201,
             openapi_extra=active | WRITE_HEADERS)
def register_repository(
    request: Request, user: Maintainer, service: Service, body: core.RegisterRepository, key: IdempotencyKey,
) -> Success[RepositoryView]:
    """按本机授权根、相对目录和 Git 引用确定固定快照。"""
    command = WriteKey.build(user.username, "register", key, body)
    return success(request, service.register(body, command))


@router.post("/repositories/{repo_id}/indexes", operation_id="api_02", summary="建立模块索引",
             status_code=202, openapi_extra=partial | WRITE_HEADERS)
def create_index(
    request: Request, user: Maintainer, service: Service, repo_id: Identifier,
    body: core.CreateIndex, key: IdempotencyKey,
) -> Success[core.IndexReceipt]:
    """冻结模块范围和测试配置。受理后可使用单文件预览，完整索引仍需测试基线。"""
    command = WriteKey.build(user.username, f"freeze:{repo_id}", key, body)
    return success(request, service.freeze(repo_id, body, command))


def require_index(service: WorkspaceService, index_id: str) -> None:
    """完整索引和基线缺一不可。不能根据预览结果提前启动任务。"""
    progress = service.progress(index_id)
    if progress.status != "ready" or not progress.baseline_id:
        raise ApiError(409, "INDEX_PENDING", "测试基线和正式索引尚未就绪，仅可预览文件")


@router.post("/tasks", operation_id="api_03", summary="创建定位任务", status_code=202,
             openapi_extra=partial | WRITE_HEADERS)
def create_task(
    user: Maintainer, service: Service, body: core.CreateTask, key: IdempotencyKey,
) -> Success[core.TaskReceipt]:
    """检查索引与基线，定位服务待下一阶段接入。"""
    require_index(service, body.index_id)
    pending()


@router.get("/tasks/{task_id}", operation_id="api_04", summary="查询任务详情", openapi_extra=metadata)
def get_task(task_id: Identifier) -> Success[core.TaskDetail]:
    """读取候选、历史轮次、事件和发布状态。"""
    pending()


@router.post("/tasks/{task_id}/attempts", operation_id="api_05", summary="确认定位与生成补丁",
             status_code=202, openapi_extra=metadata)
def confirm_target(
    task_id: Identifier, body: core.ConfirmTarget, key: IdempotencyKey,
) -> Success[core.AttemptReceipt]:
    """核对任务版本和已确认的候选，重试时关联上一轮。"""
    pending()


@router.get("/attempts/{attempt_id}", operation_id="api_06", summary="读取差异与影响",
            openapi_extra=metadata)
def get_attempt(attempt_id: Identifier) -> Success[core.AttemptDetail]:
    """按轮次查询统一差异、校验器结论、影响面与回滚步骤。"""
    pending()


@router.post("/attempts/{attempt_id}/pull-requests", operation_id="api_09",
             summary="确认并创建 PR", status_code=202, openapi_extra=metadata)
def publish(
    attempt_id: Identifier, body: core.PublishRequest, key: IdempotencyKey,
) -> Success[core.Publication]:
    """仅接受包含补丁、测试运行、版本和基准提交的显式审批。"""
    pending()


@router.get("/indexes/{index_id}", operation_id="api_11", summary="查询索引进度", openapi_extra=active)
def get_index(request: Request, service: Service, index_id: Identifier) -> Success[IndexProgress]:
    """查询登记状态、许可文件数和基线阻塞原因。"""
    return success(request, service.progress(index_id))


@router.get("/indexes/{index_id}/handoff", summary="导出已核对的联调清单")
def handoff(request: Request, service: Service, index_id: Identifier) -> Success[ScopeHandoff]:
    """以执行器共用的快照格式传递许可清单，不包含源码、账户和本机目录。"""
    return success(request, service.handoff(index_id))


@router.get("/indexes/{index_id}/preview", summary="读取模块文件树和预览统计")
def preview(request: Request, service: Service, index_id: Identifier) -> Success[Preview]:
    """展示允许、只读和排除清单，不会提前开放跨文件检索。"""
    return success(request, service.preview(index_id))


@router.get("/indexes/{index_id}/preview/{file_id}", summary="查看固定提交中的文件和定义")
def preview_file(
    request: Request, service: Service, index_id: Identifier, file_id: Identifier,
) -> Success[FilePreview]:
    """仅接受文件树返回的标识，按需读取单个文本文件。"""
    return success(request, service.read_file(index_id, file_id))


class Pagination:
    """列表共用的游标和每页数量。"""

    def __init__(self, limit: Annotated[int, Query(ge=1, le=100)] = 20, cursor: str | None = None):
        """limit 为单页记录数，cursor 为上一次响应提供的续查位置。"""
        self.limit = limit  # 每页数量上限
        self.cursor = cursor  # 上一页返回的游标


@router.get("/indexes/{index_id}/symbols", operation_id="api_12", summary="检索符号与引用",
            openapi_extra=partial)
def list_symbols(
    service: Service, index_id: Identifier, page: Annotated[Pagination, Depends()],
    q: Annotated[str, Query(max_length=200)] = "", symbol_id: Identifier | None = None,
) -> Success[core.SymbolPage]:
    """按关键字或符号编号查找定义和直接调用者。"""
    require_index(service, index_id)
    pending()


@router.get("/tasks", operation_id="api_13", summary="查询任务历史", openapi_extra=metadata)
def list_tasks(
    repo_id: Identifier, page: Annotated[Pagination, Depends()], status: core.TaskStatus | None = None,
) -> Success[core.TaskPage]:
    """在指定仓库内分页查询任务，可按状态过滤。"""
    pending()


@router.post("/tasks/{task_id}/cancel", operation_id="api_14", summary="取消任务",
             status_code=202, openapi_extra=metadata)
def cancel_task(
    task_id: Identifier, body: core.CancelTask, key: IdempotencyKey,
) -> Success[core.TaskVersion]:
    """按当前版本请求取消，并记录原因。"""
    pending()
