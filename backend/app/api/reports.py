"""评测模块负责的 API-10、15。JSON 使用统一信封，Markdown 直接下载。"""

from typing import Literal

from fastapi import APIRouter, Response

from app.api.common import IdempotencyKey, pending, reserved
from app.domain.common import Identifier, Success
from app.domain.evaluation import CreateSuite, SuiteReceipt, SuiteReport

router = APIRouter(tags=["评测管理"])  # 复用主应用注册与异常处理


@router.get(
    "/reports/{suite_id}", operation_id="api_10", summary="导出评测报告",
    openapi_extra=reserved("runner"), response_model=Success[SuiteReport],
    responses={200: {"content": {"text/markdown": {"schema": {"type": "string"}}}}},
)
def export_report(
    suite_id: Identifier, format: Literal["json", "md"] = "json",
) -> Success[SuiteReport] | Response:
    """按冻结套件导出逐例结果，未完成项与零分母原因需明确列出。"""
    pending()


@router.post("/suites", operation_id="api_15", summary="登记评测集",
             status_code=201, openapi_extra=reserved("runner"))
def create_suite(body: CreateSuite, key: IdempotencyKey) -> Success[SuiteReceipt]:
    """冻结用例和标注引用，禁止把参考答案传入模型。"""
    pending()
