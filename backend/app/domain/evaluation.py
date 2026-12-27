"""验证和评测的外部数据契约。页面只能提交标识与已登记的配置名。"""

from typing import Literal, Self

from pydantic import Field, computed_field, model_validator

from app.domain.common import Contract, Identifier
from app.runner.contracts import NodeOutcome

# 运行结束不代表允许发布。前端仅在 queued、running 期间轮询。
RunStatus = Literal["queued", "running", "finished", "failed", "timed_out", "interrupted"]


class RunRequest(Contract):
    """API-07 以轮次路径参数和校验后的补丁启动隔离测试。"""

    patch_id: Identifier = Field(description="已核验的差异制品")
    profile: Identifier = Field(description="服务端登记的配置别名")


class RunReceipt(Contract):
    """受理后返回的轮询凭据。"""

    run_id: Identifier = Field(description="运行编号")
    status: RunStatus = Field(description="重复请求可返回已有状态")


class NodeComparison(Contract):
    """同一完整 pytest 节点在基线、补丁中的结果。"""

    node_id: str = Field(min_length=1, description="含路径、类和参数化后缀")
    before: NodeOutcome = Field(description="基线状态")
    after: NodeOutcome = Field(description="本轮状态")
    duration_ms: int | None = Field(ge=0, description="未完成时为空")
    reason: str = Field(description="脱敏原因，无异常可为空串")


class RunDetail(RunReceipt):
    """API-08 分母采用冻结清单，新增节点另列。"""

    passed: int = Field(ge=0, description="基线清单中通过数量")
    total: int = Field(ge=0, description="基线节点总数")
    nodes: list[NodeComparison] = Field(description="运行中可返回部分已完成项")
    added_nodes: list[NodeComparison] = Field(default_factory=list, description="新增节点")
    diagnosis: str | None = Field(default=None, description="运行中断时的原因和建议操作")
    blockers: list[str] = Field(default_factory=list, description="阻止提交的原因")

    @model_validator(mode="after")
    def validate_counts(self) -> Self:
        """拒绝重复节点和不可能的统计值。"""
        if self.passed > self.total or len(self.nodes) > self.total:
            raise ValueError("节点数超出基线清单")
        # 补丁新增的节点不得同时占用基线名额，也不能重复计数。
        identifiers = [node.node_id for node in self.nodes + self.added_nodes]
        if len(set(identifiers)) != len(identifiers):
            raise ValueError("节点重复")
        if self.status == "finished":
            # 结束时按基线清单逐个补齐缺失项。新增节点不参与通过率计算。
            if len(self.nodes) != self.total:
                raise ValueError("缺失的基线节点须标记为 missing")
            if self.passed != sum(node.after == "passed" for node in self.nodes):
                raise ValueError("通过数量与基线节点明细不符")
        return self


class SuiteCase(Contract):
    """API-15 只登记答案引用，模型不可访问参考内容。"""

    case_id: Identifier = Field(description="套件内唯一")
    task_id: Identifier = Field(description="任务编号")
    truth_ref: Identifier = Field(description="标注清单键")
    source_type: Literal["historical", "seeded"] = Field(description="历史或人工植入")


class CreateSuite(Contract):
    """冻结同一仓库下的评测任务清单。"""

    name: str = Field(min_length=1, description="评测集名称")
    repo_id: Identifier = Field(description="共同仓库")
    cases: list[SuiteCase] = Field(min_length=1, max_length=200, description="待冻结清单")

    @model_validator(mode="after")
    def unique_cases(self) -> Self:
        """与 suite_cases 表的两个唯一约束保持一致。"""
        if len({item.case_id for item in self.cases}) != len(self.cases):
            raise ValueError("用例编号重复")
        if len({item.task_id for item in self.cases}) != len(self.cases):
            raise ValueError("任务重复")
        return self


class SuiteReceipt(Contract):
    """套件登记成功后生成的快照标识。"""

    suite_id: Identifier = Field(description="报告接口使用的套件号")
    case_count: int = Field(ge=1, le=200, description="登记用例数量")
    manifest_hash: str = Field(description="冻结清单摘要")


class CaseResult(Contract):
    """逐例状态和脱敏证据，可在执行未完成时查询。"""

    task_id: Identifier = Field(description="任务编号")
    status: Literal["pending", "finished", "failed", "interrupted"] = Field(description="统计状态")
    revision: str | None = Field(default=None, description="仓库提交号")
    evidence: list[str] = Field(default_factory=list, description="脱敏证据引用")


class Metric(Contract):
    """按原始计数计算比例或平均耗时，避免 JSON 和 Markdown 各自计算。"""

    numerator: int = Field(ge=0, description="分子，计数或累计耗时毫秒数")
    denominator: int = Field(ge=0, description="分母，纳入统计的样本数")
    reason: str | None = Field(default=None, description="分母为零时必须解释原因")

    @model_validator(mode="after")
    def require_reason(self) -> Self:
        """区分无有效样本和有效样本全失败。"""
        if not self.denominator and not (self.reason or "").strip():
            raise ValueError("分母为零时须说明不可计算原因")
        return self

    @computed_field(description="未经舍入的商，分母为零时返回 null")
    @property
    def value(self) -> float | None:
        """由服务端根据分子分母统一计算，展示层自行设置精度。"""
        return self.numerator / self.denominator if self.denominator else None


class SuiteReport(Contract):
    """API-10 报告包含逐例状态、原始计数与不可计算的原因。"""

    suite_id: Identifier = Field(description="冻结套件")
    total_cases: int = Field(ge=0, description="用例总数")
    completed: int = Field(ge=0, description="已完成用例数")
    cases: list[CaseResult] = Field(description="逐例结果")
    passed: int = Field(ge=0, description="通过节点总数")
    total: int = Field(ge=0, description="冻结节点总数")
    exceptions: list[str] = Field(description="异常、缺失与零分母说明")
    metrics: dict[str, Metric] = Field(default_factory=dict, description="按指标名记录计算依据及结果")

    @model_validator(mode="after")
    def validate_totals(self) -> Self:
        """未完成项仍单列，报告中的计数不能超出冻结清单。"""
        if self.completed > self.total_cases or self.passed > self.total:
            raise ValueError("报告计数超过总数")
        if len({case.task_id for case in self.cases}) != len(self.cases) or len(self.cases) != self.total_cases:
            raise ValueError("报告应逐一列出冻结任务")
        return self
