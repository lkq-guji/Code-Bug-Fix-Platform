"""验证模块负责的 API-07、08，沿用主应用 SQLite、错误信封和后台执行器。"""

import sqlite3
from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.api.common import IdempotencyKey, get_db, implemented, success
from app.domain.common import Identifier, Success
from app.domain.evaluation import RunDetail, RunReceipt, RunRequest
from app.runner import service

router = APIRouter(tags=["隔离测试"])  # 统一挂载到 /api/v1


@router.post("/attempts/{attempt_id}/runs", operation_id="api_07", summary="启动隔离验证",
             status_code=202, openapi_extra=implemented("runner"))
def start_run(
    attempt_id: Identifier, body: RunRequest, key: IdempotencyKey, request: Request,
    db: Annotated[sqlite3.Connection, Depends(get_db)],
) -> Success[RunReceipt]:
    """核对补丁与冻结基线，短事务登记后立即返回 queued，执行交给后台线程。"""
    actor = getattr(request.state, "actor", None) or "local"
    receipt = service.start_run(
        attempt_id, body.patch_id, body.profile, key, db=db,
        runtime=request.app.state.runner, actor=actor,
    )
    return success(request, receipt)


@router.get("/runs/{run_id}", operation_id="api_08", summary="查询运行结果",
            openapi_extra=implemented("runner"))
def get_run(
    run_id: Identifier, request: Request, db: Annotated[sqlite3.Connection, Depends(get_db)],
) -> Success[RunDetail]:
    """按运行编号查询逐项对照。测试结束与允许提交分别判定。"""
    detail = service.get_run(run_id, db=db, runtime=request.app.state.runner)
    return success(request, detail)
