"""组长的仓库、索引、定位、审批和历史接口。首阶段只发布类型契约。"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.common import IdempotencyKey, pending, reserved
from app.domain import core
from app.domain.common import Identifier, Success

router = APIRouter(tags=["仓库与修复"])  # 前缀由主应用统一指定。
metadata = reserved("core")  # 供联调工作台识别分工


@router.post("/repositories", operation_id="api_01", summary="登记仓库",
             status_code=201, openapi_extra=metadata)
def register_repository(body: core.RegisterRepository, key: IdempotencyKey) -> Success[core.Repository]:
    """按本机授权根、相对目录和 Git 引用确定固定快照。"""
    pending()


@router.post("/repositories/{repo_id}/indexes", operation_id="api_02", summary="建立模块索引",
             status_code=202, openapi_extra=metadata)
def create_index(
    repo_id: Identifier, body: core.CreateIndex, key: IdempotencyKey,
) -> Success[core.IndexReceipt]:
    """在指定仓库冻结模块范围和测试配置。"""
    pending()


@router.post("/tasks", operation_id="api_03", summary="创建定位任务",
             status_code=202, openapi_extra=metadata)
def create_task(body: core.CreateTask, key: IdempotencyKey) -> Success[core.TaskReceipt]:
    """基于已就绪的索引和问题描述受理定位任务。"""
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


@router.get("/indexes/{index_id}", operation_id="api_11", summary="查询索引进度", openapi_extra=metadata)
def get_index(index_id: Identifier) -> Success[core.IndexDetail]:
    """查询构建状态、基线编号和解析异常。"""
    pending()


class Pagination:
    """列表共用的游标和每页数量。"""

    def __init__(self, limit: Annotated[int, Query(ge=1, le=100)] = 20, cursor: str | None = None):
        self.limit = limit  # 每页数量上限
        self.cursor = cursor  # 上一页返回的游标


@router.get("/indexes/{index_id}/symbols", operation_id="api_12", summary="检索符号与引用",
            openapi_extra=metadata)
def list_symbols(
    index_id: Identifier, page: Annotated[Pagination, Depends()],
    q: Annotated[str, Query(max_length=200)] = "", symbol_id: Identifier | None = None,
) -> Success[core.SymbolPage]:
    """按关键字或符号编号查找定义和直接调用者。"""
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
