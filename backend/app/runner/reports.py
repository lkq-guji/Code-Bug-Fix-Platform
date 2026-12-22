"""验证组的报告导出入口。API-10 根据导出格式选择响应类型。"""

from typing import Literal

from app.domain.evaluation import SuiteReport


def export_report(suite_id: str, output_format: Literal["json", "md"]) -> SuiteReport | str:
    """读取冻结清单。JSON 返回结构化报告，Markdown 返回待下载的脱敏正文。"""
    raise NotImplementedError("评测统计待接入")
