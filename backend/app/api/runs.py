"""验证模块负责的 API-07、08，沿用主应用 SQLite、错误信封和后台执行器。"""

import sqlite3
from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.api.sessions import Maintainer, WRITE_HEADERS
from app.api.core import Service
from app.api.common import IdempotencyKey, get_db, implemented, success
from app.domain.common import Identifier, Success
from app.domain.evaluation import RunDetail, RunReceipt, RunRequest
from app.runner import service

router = APIRouter(tags=["隔离测试"])  # 统一挂载到 /api/v1


@router.post("/attempts/{attempt_id}/runs", operation_id="api_07", summary="启动隔离验证",
             status_code=202, openapi_extra=implemented("runner") | WRITE_HEADERS)
def start_run(
    user: Maintainer, workspace: Service,
    attempt_id: Identifier, body: RunRequest, key: IdempotencyKey, request: Request,
    db: Annotated[sqlite3.Connection, Depends(get_db)],
) -> Success[RunReceipt]:
    """核对补丁与冻结基线，短事务登记后立即返回 queued，执行交给后台线程。"""
    actor = user.username
    from app.agent.workflow import check_root
    link = db.execute("""SELECT i.repo_id,i.index_id FROM attempts a JOIN tasks t USING(task_id)
                         JOIN indexes_registry i USING(index_id) WHERE attempt_id=?""", (attempt_id,)).fetchone()
    if link:
        workspace.registered(link["index_id"])
        check_root(workspace, request.app.state.runner, workspace.repository(link[0]))
    receipt = service.start_run(
        attempt_id, body.patch_id, body.profile, key, db=db,
        runtime=request.app.state.runner, actor=actor,
    )
    return success(request, receipt)


@router.get("/runs/{run_id}", operation_id="api_08", summary="查询运行结果",
            openapi_extra=implemented("runner") | WRITE_HEADERS)
def get_run(
    workspace: Service,
    run_id: Identifier, request: Request, db: Annotated[sqlite3.Connection, Depends(get_db)],
) -> Success[RunDetail]:
    """按运行编号查询逐项对照。测试结束与允许提交分别判定。"""
    link = db.execute("SELECT repo_id FROM runs JOIN indexes_registry USING(index_id) WHERE run_id=?", (run_id,)).fetchone()
    if link:
        workspace.repository(link[0])
    detail = service.get_run(run_id, db=db, runtime=request.app.state.runner)
    return success(request, detail)
