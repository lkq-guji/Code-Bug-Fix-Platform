"""修复流程与执行器之间传递的可信快照、补丁检查和基线数据。"""

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domain.common import Identifier, Revision

# 缺失与跳过分开存储，便于报告保留冻结清单中的全部节点。
NodeOutcome = Literal["passed", "failed", "error", "skipped", "missing"]


class RunnerModel(BaseModel):
    """拒绝未知字段，交接以后不能原地覆盖快照或结果。"""

    model_config = ConfigDict(extra="forbid", frozen=True)


class Snapshot(RunnerModel):
    """一个索引对应一个提交及一份已冻结的修改许可清单。"""

    repo_id: Identifier = Field(description="已登记的仓库快照编号")
    revision: Revision = Field(description="完整提交号")
    index_id: Identifier = Field(description="代码索引编号")
    scope_id: Identifier = Field(description="修改许可清单编号")


class TargetSymbol(RunnerModel):
    """维护者已确认的函数定义，首尾行号从 1 起算且包含两端。"""

    symbol_id: Identifier = Field(description="当前索引内的符号编号")
    path: str = Field(min_length=1, description="仓库相对路径，实际访问前由校验器复核")
    qualified_name: str = Field(min_length=1, description="包含模块、类等上下文的限定名")
    line_start: int = Field(ge=1, description="定义起始行")
    line_end: int = Field(ge=1, description="定义结束行")

    @model_validator(mode="after")
    def check_lines(self) -> Self:
        """禁止把倒置的范围交给补丁校验器。"""
        if self.line_end < self.line_start:
            raise ValueError("结束行必须大于或等于起始行")
        return self


class PatchCheck(RunnerModel):
    """一项路径、范围、语法或差异检查，供 API-06 展示。"""

    name: str = Field(min_length=1, description="检查名称")
    passed: bool = Field(description="本项是否通过")
    message: str = Field(description="已脱敏的说明或拒绝原因")
    path: str | None = Field(default=None, description="有明确文件时填写仓库相对路径")
    line: int | None = Field(default=None, ge=1, description="有明确位置时填写行号")


class ValidationResult(RunnerModel):
    """绑定补丁内容与原始目标，调用方可据此核对即将执行的差异。"""

    snapshot: Snapshot = Field(description="对应提交、索引及授权范围")
    target_symbol: TargetSymbol = Field(description="确认的目标函数")
    patch_id: Identifier | None = Field(description="差异制品编号，未生成制品时为空")
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$", description="差异原始字节的十六进制摘要")
    passed: bool = Field(description="整份补丁的结论")
    checks: tuple[PatchCheck, ...] = Field(min_length=1, description="逐项检查记录")

    @model_validator(mode="after")
    def check_verdict(self) -> Self:
        """防止上游误把存在失败项或缺少制品的结果当作可运行补丁。"""
        if self.passed and (not self.patch_id or not all(item.passed for item in self.checks)):
            raise ValueError("校验通过时必须具备补丁编号且全部检查通过")
        return self


class BaselineNode(RunnerModel):
    """原始提交上一条 pytest 用例的执行结果。"""

    node_id: str = Field(min_length=1, description="包含路径、类名及参数化后缀的完整节点名")
    outcome: NodeOutcome = Field(description="运行结果分类")
    duration_ms: int | None = Field(default=None, ge=0, description="未完成的耗时记为空")
    reason: str = Field(default="", description="脱敏后的失败或跳过原因")


class Baseline(RunnerModel):
    """冻结节点清单，后续对照均以完整节点名为准。"""

    baseline_id: Identifier = Field(description="原始提交的运行编号，即基线记录的 run_id")
    index_id: Identifier = Field(description="关联索引编号")
    profile: Identifier = Field(description="受信测试配置别名")
    nodes: tuple[BaselineNode, ...] = Field(min_length=1, description="全部基线节点与逐项结果")

    @model_validator(mode="after")
    def check_unique_nodes(self) -> Self:
        """同一条用例重复计入会造成评测分母偏大。"""
        if len({node.node_id for node in self.nodes}) != len(self.nodes):
            raise ValueError("基线节点标识必须唯一")
        return self
