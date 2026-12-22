"""验证模块负责的 API-07、08。路由已挂载，后续接入 runner.service。"""

from fastapi import APIRouter

from app.api.common import IdempotencyKey, pending, reserved
from app.domain.common import Identifier, Success
from app.domain.evaluation import RunDetail, RunReceipt, RunRequest

router = APIRouter(tags=["隔离测试"])  # 统一挂载到 /api/v1


@router.post("/attempts/{attempt_id}/runs", operation_id="api_07", summary="启动隔离验证",
             status_code=202, openapi_extra=reserved("runner"))
def start_run(
    attempt_id: Identifier, body: RunRequest, key: IdempotencyKey,
) -> Success[RunReceipt]:
    """提交已校验的补丁编号与配置别名。后续实现需按请求键和活动轮次去重。"""
    pending()


@router.get("/runs/{run_id}", operation_id="api_08", summary="查询运行结果",
            openapi_extra=reserved("runner"))
def get_run(run_id: Identifier) -> Success[RunDetail]:
    """按运行编号查询逐项对照。测试结束与允许提交分别判定。"""
    pending()
