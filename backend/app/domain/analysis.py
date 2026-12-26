"""跨文件分析只读契约，与需要真实测试基线的修复任务分开。"""

from typing import Literal

from pydantic import Field, model_validator

from app.domain.common import Contract, Identifier


class AnalysisQuery(Contract):
    """符号模式可列出全部定义，定位模式必须提供问题描述。"""

    mode: Literal["symbols", "locate"] = "symbols"
    query: str = Field(default="", max_length=4000, description="限定名、路径或问题描述")
    expected: str = Field(default="", max_length=1500, description="可选的预期行为")
    stack: str = Field(default="", max_length=16000, description="只提取堆栈中的文件和行号，不存储原文")
    offset: int = Field(default=0, ge=0, description="符号列表起点，页长为 30")

    @model_validator(mode="after")
    def require_text(self):
        """空描述不能生成看似有效的推荐。"""
        if self.mode == "locate" and not self.query.strip():
            raise ValueError("请描述实际行为")
        return self


class Position(Contract):
    """文件编号绑定当前冻结范围，行号从 1 起算。"""

    file_id: Identifier
    path: str
    name: str = Field(description="限定名")
    line: int = Field(description="实际跳转行号")


class Call(Position):
    """仅展示范围内的调用点，动态分派单独标记。"""

    column: int = Field(description="调用表达式在该行的 UTF-8 字节偏移，从 0 开始")
    uncertain: bool = Field(description="仅为动态调用疑点，需人工核实")


class Match(Position):
    """检索证据和调用位置均来自同一固定提交。"""

    symbol_id: Identifier
    start: int
    end: int
    snippet: str
    evidence_line: int = Field(description="证据片段起始行，独立于定义跳转位置")
    matched: list[str] = Field(description="片段中出现的检索词")
    lexical: int | None = None
    semantic: int | None = None
    score: float | None = None
    frame: bool = False
    callers: list[Call]
    callees: list[Call]


class AnalysisResult(Contract):
    """页面按实际使用的检索方式展示降级提示。"""

    route: Literal["symbols", "bm25", "hybrid"]
    total: int
    definitions: int
    calls: int
    uncertain: int
    failed: list[str]
    results: list[Match]
