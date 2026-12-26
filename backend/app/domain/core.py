"""仓库、索引、任务和发布模块的 HTTP 契约。"""

from datetime import datetime
from pathlib import PureWindowsPath
from typing import Annotated, Literal, Self

from pydantic import Field, StringConstraints, field_validator, model_validator

from app.domain.common import Contract, Identifier, Revision
from app.runner.contracts import PatchCheck, TargetSymbol

# 只接受非空描述。客户端以服务端状态为准，版本号用于并发确认。
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
TaskStatus = Literal[
    "locating", "awaiting_target", "generating", "validated", "testing", "review",
    "published", "failed", "rejected", "cancelling", "cancelled", "interrupted",
]
AttemptStatus = Literal["generating", "validated", "testing", "passed", "failed", "rejected"]


def validate_path(value: str) -> str:
    """检查请求中可见的路径格式。真正访问文件前还必须核对授权根与链接。"""
    path = PureWindowsPath(value)
    if path.anchor or ".." in path.parts or "\x00" in value:
        raise ValueError("需要仓库相对路径")
    return path.as_posix()


class RegisterRepository(Contract):
    """API-01 根据本机目录别名登记一个提交。"""

    root_key: Identifier = Field(description="已配置的授权根")
    relative_path: Text = Field(description="根目录下的相对位置")
    ref: Text = Field(max_length=255, description="待解析分支、标签或提交号")
    check_path = field_validator("relative_path")(validate_path)


class Repository(Contract):
    """工作区状态只作提示，所有操作绑定固定提交。"""

    repo_id: Identifier = Field(description="仓库快照编号")
    revision: Revision = Field(description="Git 完整提交号")
    dirty: bool = Field(description="登记时是否有未提交改动")


class CreateIndex(Contract):
    """API-02 限定单模块索引的可写范围和基线配置。"""

    module: Text = Field(description="模块相对目录")
    profile: Identifier = Field(description="后端测试配置别名")
    check_path = field_validator("module")(validate_path)


class IndexReceipt(Contract):
    """模块索引受理凭据。"""

    index_id: Identifier = Field(description="轮询使用的编号")
    scope_id: Identifier = Field(description="冻结的可写范围")
    status: Literal["queued", "building", "ready", "failed"] = Field(description="构建状态")


class IndexDetail(IndexReceipt):
    """API-11 索引详情，基线仅在就绪后可用。"""

    baseline_id: Identifier | None = Field(description="基线运行标识")
    errors: list[str] = Field(description="脱敏后的解析或环境异常")
    file_count: int = Field(ge=0, description="已处理文件数")


class SymbolDetail(TargetSymbol):
    """API-12 使用与校验器一致的目标符号，附带调用方限定名。"""

    callers: list[str] = Field(description="直接调用方")


class SymbolPage(Contract):
    """按索引分页的符号列表。"""

    items: list[SymbolDetail] = Field(description="本页符号")
    next_cursor: str | None = Field(description="末页为空")


class CreateTask(Contract):
    """API-03 提交问题描述和复现信息。"""

    index_id: Identifier = Field(description="已就绪的索引")
    issue: Text = Field(max_length=4000, description="实际行为和复现步骤")
    expected: Text = Field(max_length=1500, description="期望行为")
    stack: str | None = Field(default=None, max_length=16000, description="可选的脱敏报错栈")


class TaskReceipt(Contract):
    """任务编号和当前状态。"""

    task_id: Identifier = Field(description="任务编号")
    status: TaskStatus = Field(description="主流程状态")


class TaskVersion(TaskReceipt):
    """写入时必须核对客户端看到的版本。"""

    version: int = Field(ge=1, description="单调递增的任务版本")


class HistoryChange(Contract):
    version: int = Field(ge=1)
    deleted: bool


class TaskSummary(TaskVersion):
    """API-13 列表项。"""

    issue: str
    expected: str
    index_id: Identifier
    created_at: datetime = Field(description="UTC 创建时间")


class TaskPage(Contract):
    """任务历史查询结果。"""

    items: list[TaskSummary] = Field(description="按时间与主键倒序")
    next_cursor: str | None = Field(description="末页为空")


class Candidate(Contract):
    """人工确认前展示的候选函数。"""

    id: Identifier = Field(description="确认时传入 candidate_id")
    path: str = Field(description="相对文件名")
    symbol: str = Field(description="限定名")
    line: int = Field(ge=1, description="定义行")
    reason: str = Field(description="排序依据")
    callers: list[str] = Field(description="可能受影响的调用方")


class ConfirmTarget(Contract):
    """API-05 首次确认与失败重试共用请求。"""

    diff: str | None = Field(default=None, max_length=64000, description="人工提供的统一差异，留空调用模型")
    candidate_id: Identifier = Field(description="选定的候选")
    version: int = Field(ge=1, description="防止提交过期选择")
    previous_attempt_id: Identifier | None = Field(default=None, description="重试时的上一轮")
    reason: Text | None = Field(default=None, description="重试原因")

    @model_validator(mode="after")
    def validate_retry(self) -> Self:
        """重试必须同时提供上一轮和原因。"""
        if (self.previous_attempt_id is None) != (self.reason is None):
            raise ValueError("重试信息不完整")
        return self


class AttemptReceipt(Contract):
    """单轮生成及验证状态。"""

    attempt_id: Identifier = Field(description="轮次标识")
    status: AttemptStatus = Field(description="当前阶段")


class AttemptDetail(AttemptReceipt):
    local_applied: bool = False
    """API-06 以同一轮次关联差异、检查和测试记录。"""

    patch_id: Identifier | None = Field(description="补丁尚未生成时为空")
    diff: str | None = Field(description="统一差异文本")
    checks: list[PatchCheck] = Field(description="与内部校验器共享检查类型")
    impact: list[str] | None = Field(description="影响的符号和路径")
    rollback: str | None = Field(description="恢复步骤")
    runs: list[Identifier] = Field(description="对应的运行编号")


class PublishRequest(Contract):
    """API-09 审批绑定到特定版本与运行结果。"""

    patch_id: Identifier = Field(description="已审查补丁")
    target: Identifier = Field(description="授权分支别名")
    confirmed: Literal[True] = Field(description="必须显式确认")
    run_id: Identifier = Field(description="已核对的测试运行")
    version: int = Field(ge=1, description="审批时的任务版本")
    base_revision: Revision = Field(description="远端基准提交")

    @field_validator("confirmed", mode="before")
    @classmethod
    def require_explicit_approval(cls, value: object) -> Literal[True]:
        """在类型转换前检查原始 JSON 值，数字 1 不能代替人工确认。"""
        if value is not True:
            raise ValueError("需要显式确认本次发布")
        return True


class Publication(Contract):
    """远端结果未知时保留原发布编号，先核对再重试。"""

    publication_id: Identifier = Field(description="本地发布记录")
    status: Literal["pending", "published", "failed", "unknown"] = Field(description="远端确认状态")
    remote_url: str | None = Field(default=None, description="成功后返回 PR 链接")


class TaskDetail(TaskSummary):
    """API-04 刷新时恢复候选、轮次及提交信息。"""

    suites: list[Identifier]
    candidates: list[Candidate] = Field(max_length=3, description="排名前三的函数")
    attempts: list[AttemptReceipt] = Field(description="历史轮次")
    events: list[str] = Field(description="已脱敏的事件摘要")
    publication: Publication | None = Field(description="尚未提交时为空")


class CancelTask(Contract):
    """API-14 请求取消活动任务。"""

    version: int = Field(ge=1, description="预期任务版本")
    reason: Text = Field(max_length=300, description="取消原因")
