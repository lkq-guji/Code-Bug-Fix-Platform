"""仓库与修复路由。单文件结构预览独立于正式索引。"""

import sqlite3
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from app.api.common import ApiError, IdempotencyKey, get_db, success
from app.api.sessions import WRITE_HEADERS, Maintainer, User
from app.domain import core
from app.domain.analysis import AnalysisQuery, AnalysisResult
from app.indexing.analysis import analyze
from app.indexing.overview import overview, discover
from app.domain.common import Identifier, Success
from app.domain.workspace import FilePreview, IndexProgress, Preview, RepositoryView, ScopeHandoff, Workspace
from app.indexing.workspace import WorkspaceService
from app.agent import workflow
from app.publication.local import LocalEdit, edit
from app.agent.generate import generate, recheck
from app.publication.github import publish as publish_pr
from app.storage.requests import WriteKey

router = APIRouter(tags=["仓库与修复"])  # 前缀由主应用统一指定。
active = {"x-owner": "core", "x-stage": "active"}

def workspace(request: Request, user: User, db: Annotated[sqlite3.Connection, Depends(get_db)]) -> WorkspaceService:
    """每次按当前登录者与当前请求连接创建服务。"""
    service = WorkspaceService(db, request.app.state.settings, user.roots)
    service.runtime = request.app.state.runner
    service.runner_profiles = request.app.state.runner.config.profiles
    service.runner_roots = request.app.state.runner.config.roots
    return service


Service = Annotated[WorkspaceService, Depends(workspace)]


@router.post("/indexes/{index_id}/prepare", summary="明确授权后采集测试基线", openapi_extra=WRITE_HEADERS)
def prepare_index(request: Request, service: Service, user: Maintainer, index_id: Identifier) -> Success[IndexProgress]:
    return success(request, workflow.prepare(service, request.app.state.runner, index_id))


@router.get("/publication-targets", summary="核对已配置的课程仓库与目标分支")
def publication_targets(request: Request, user: User) -> Success[dict[str, str]]:
    settings = request.app.state.settings
    return success(request, settings.publish_targets if user.role == "maintainer" and settings.github_token else {})


@router.post("/repositories/{repo_id}/discover", summary="跨目录只读查找相关函数")
def find_scope(request: Request, service: Service, repo_id: Identifier, body: AnalysisQuery) -> Success[dict]:
    return success(request, discover(service, repo_id, body.query))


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
             status_code=202, openapi_extra=active | WRITE_HEADERS)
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
             openapi_extra=active | WRITE_HEADERS)
def create_task(
    request: Request, user: Maintainer, service: Service, body: core.CreateTask, key: IdempotencyKey,
) -> Success[core.TaskReceipt]:
    """检查索引与基线，使用本地分析生成候选。"""
    require_index(service, body.index_id)
    tid = workflow.create(service, body, WriteKey.build(user.username, "create_task", key, body))
    return success(request, core.TaskReceipt(task_id=tid, status=workflow.task_row(service, tid)["status"]))


@router.get("/tasks/{task_id}", operation_id="api_04", summary="查询任务详情", openapi_extra=active)
def get_task(request: Request, service: Service, task_id: Identifier) -> Success[core.TaskDetail]:
    """读取候选、历史轮次、事件和发布状态。"""
    return success(request, workflow.detail(service, task_id))


@router.post("/tasks/{task_id}/attempts", operation_id="api_05", summary="确认定位与生成补丁",
             status_code=202, openapi_extra=active | WRITE_HEADERS)
def confirm_target(
    request: Request, user: Maintainer, service: Service,
    task_id: Identifier, body: core.ConfirmTarget, key: IdempotencyKey,
) -> Success[core.AttemptReceipt]:
    """核对任务版本和已确认的候选，重试时关联上一轮。"""
    return success(request, generate(service, request.app.state.runner, task_id, body,
                                     WriteKey.build(user.username, "generate:"+task_id, key, body)))


@router.post("/attempts/{attempt_id}/recheck", summary="重新检查被临时副本故障阻断的补丁", openapi_extra=WRITE_HEADERS)
def recheck_attempt(request: Request, service: Service, user: Maintainer, attempt_id: Identifier,
                    key: IdempotencyKey) -> Success[core.AttemptReceipt]:
    write = WriteKey.build(user.username, "recheck:" + attempt_id, key, core.AttemptReceipt(
        attempt_id=attempt_id, status="rejected"))
    return success(request, recheck(service, request.app.state.runner, attempt_id, write))


@router.get("/attempts/{attempt_id}", operation_id="api_06", summary="读取差异与影响",
            openapi_extra=active)
def get_attempt(request: Request, service: Service, attempt_id: Identifier) -> Success[core.AttemptDetail]:
    """按轮次查询统一差异、校验器结论、影响面与回滚步骤。"""
    return success(request, workflow.attempt(service, request.app.state.runner, attempt_id))


@router.post("/attempts/{attempt_id}/local", summary="写入或撤销已验证的本地补丁", openapi_extra=WRITE_HEADERS)
def local_edit(request: Request, service: Service, user: Maintainer, attempt_id: Identifier,
               body: LocalEdit, key: IdempotencyKey) -> Success[bool]:
    return success(request, edit(service, request.app.state.runner, attempt_id, body,
                                 WriteKey.build(user.username, "local:"+attempt_id, key, body)))


@router.post("/attempts/{attempt_id}/pull-requests", operation_id="api_09",
             summary="确认并创建 PR", status_code=202, openapi_extra=active | WRITE_HEADERS)
def publish(
    request: Request, user: Maintainer, service: Service,
    attempt_id: Identifier, body: core.PublishRequest, key: IdempotencyKey,
) -> Success[core.Publication]:
    """仅接受包含补丁、测试运行、版本和基准提交的显式审批。"""
    return success(request, publish_pr(service, request.app.state.runner, attempt_id, body,
                                       WriteKey.build(user.username, "publish:"+attempt_id, key, body)))


@router.get("/indexes/{index_id}", operation_id="api_11", summary="查询索引进度", openapi_extra=active)
def get_index(request: Request, service: Service, index_id: Identifier) -> Success[IndexProgress]:
    """查询登记状态、许可文件数和基线阻塞原因。"""
    return success(request, service.progress(index_id))


@router.get("/indexes/{index_id}/handoff", summary="导出已核对的联调清单")
def handoff(request: Request, service: Service, index_id: Identifier) -> Success[ScopeHandoff]:
    """以执行器共用的快照格式传递许可清单，不包含源码、账户和本机目录。"""
    return success(request, service.handoff(index_id))


@router.get("/indexes/{index_id}/overview", summary="读取模块职责、调用关系与静态风险")
def read_overview(request: Request, service: Service, index_id: Identifier) -> Success[dict]:
    _, files, _ = service.verified_scope(index_id)
    return success(request, overview(index_id, files))


@router.post("/indexes/{index_id}/analysis", summary="检索冻结模块和预览定位证据", openapi_extra=WRITE_HEADERS)
def analysis(request: Request, service: Service, index_id: Identifier, body: AnalysisQuery) -> Success[AnalysisResult]:
    """问题只通过请求体传递，分析不创建修复任务，不写入正式索引。"""
    _, files, _ = service.verified_scope(index_id)
    return success(request, analyze(index_id, files, body))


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
            openapi_extra=active)
def list_symbols(
    request: Request, service: Service, index_id: Identifier, page: Annotated[Pagination, Depends()],
    q: Annotated[str, Query(max_length=200)] = "", symbol_id: Identifier | None = None,
) -> Success[core.SymbolPage]:
    """按关键字或符号编号查找定义和直接调用者。"""
    require_index(service, index_id)
    return success(request, workflow.symbols(service.db, index_id, q, symbol_id, page))


@router.get("/tasks", operation_id="api_13", summary="查询任务历史", openapi_extra=active)
def list_tasks(
    request: Request, service: Service, repo_id: Identifier, page: Annotated[Pagination, Depends()], status: core.TaskStatus | None = None,
    deleted: bool = False,
) -> Success[core.TaskPage]:
    """在指定仓库内分页查询任务，可按状态过滤。"""
    service.repository(repo_id)
    return success(request, workflow.paginate(service.db,
        """SELECT t.* FROM tasks t JOIN indexes_registry i USING(index_id)
           WHERE repo_id=? AND (? IS NULL OR t.status=?)
           AND COALESCE((SELECT kind='history_delete' FROM events e WHERE e.task_id=t.task_id
                         AND e.kind IN ('history_delete','history_restore')
                         ORDER BY e.event_id DESC LIMIT 1), 0)=?
           ORDER BY created_at DESC,task_id DESC""",
        (repo_id, status, status, deleted), page, workflow.summary, core.TaskPage))


@router.post("/tasks/{task_id}/history", summary="删除或恢复历史任务", openapi_extra=WRITE_HEADERS)
def change_history(request: Request, service: Service, user: Maintainer, task_id: Identifier,
                   body: core.HistoryChange, key: IdempotencyKey) -> Success[str]:
    """只改变历史列表可见性，保留评测引用和本机撤销依据。"""
    db = service.db
    write = WriteKey.build(user.username, "history:"+task_id, key, body)
    workflow.task_row(service, task_id)

    def save():
        row = workflow.task_row(service, task_id)
        workflow.require(row["version"] == body.version, "任务已更新，请刷新历史记录后重试")
        if body.deleted:
            workflow.require(row["status"] not in {"locating", "generating", "testing", "cancelling"},
                             "任务正在处理，请等待结束后再删除")
        kind = "history_delete" if body.deleted else "history_restore"
        workflow.event(db, task_id, user.username, kind, "从历史删除" if body.deleted else "恢复历史任务")
        return task_id

    return success(request, write.record(db, save))


@router.post("/tasks/{task_id}/cancel", operation_id="api_14", summary="取消任务",
             status_code=202, openapi_extra=active | WRITE_HEADERS)
def cancel_task(
    request: Request, user: Maintainer, service: Service,
    task_id: Identifier, body: core.CancelTask, key: IdempotencyKey,
) -> Success[core.TaskVersion]:
    """按当前版本请求取消，并记录原因。"""
    return success(request, workflow.cancel(service, request.app.state.runner, task_id, body,
                                            WriteKey.build(user.username, "cancel:"+task_id, key, body)))
