"""评测模块负责的 API-10、15。JSON 使用统一信封，Markdown 直接下载。"""

import sqlite3
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response

from app.api.sessions import Maintainer, WRITE_HEADERS
from app.api.core import Service
from app.api.common import IdempotencyKey, get_db, implemented, success
from app.domain.common import Identifier, Success
from app.domain.evaluation import CreateSuite, SuiteReceipt, SuiteReport
from app.runner import reports

router = APIRouter(tags=["评测管理"])  # 复用主应用注册与异常处理


@router.get(
    "/reports/{suite_id}", operation_id="api_10", summary="导出评测报告",
    openapi_extra=implemented("runner"), response_model=Success[SuiteReport],
    responses={200: {"content": {"text/markdown": {"schema": {"type": "string"}}}}},
)
def export_report(
    workspace: Service,
    suite_id: Identifier, request: Request, db: Annotated[sqlite3.Connection, Depends(get_db)],
    format: Literal["json", "md"] = "json",
) -> Success[SuiteReport] | Response:
    """按冻结套件导出逐例结果，未完成项与零分母原因需明确列出。"""
    link = db.execute("SELECT repo_id FROM suites WHERE suite_id=?", (suite_id,)).fetchone()
    if link:
        workspace.repository(link[0])
    exported = reports.export_report(suite_id, format, db=db)
    if format == "md":
        return Response(
            content=exported, media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{suite_id}.md"'},
        )
    return success(request, exported)


@router.post("/suites", operation_id="api_15", summary="登记评测集",
             status_code=201, openapi_extra=implemented("runner") | WRITE_HEADERS)
def create_suite(
    user: Maintainer, workspace: Service,
    body: CreateSuite, key: IdempotencyKey, request: Request,
    db: Annotated[sqlite3.Connection, Depends(get_db)],
) -> Success[SuiteReceipt]:
    """冻结用例和标注引用，禁止把参考答案传入模型。"""
    workspace.repository(body.repo_id)
    actor = user.username
    receipt = reports.create_suite(db, body, key, actor=actor)
    return success(request, receipt)
