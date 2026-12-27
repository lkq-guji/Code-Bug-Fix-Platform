"""快照浏览相关的契约，与正式语义索引的就绪状态分开。"""

from typing import Literal

from pydantic import Field

from app.domain.common import Contract, Identifier
from app.domain.core import IndexDetail, IndexReceipt, Repository
from app.runner.contracts import BaselineNode, Snapshot


class SnapshotRef(Repository):
    """列表只使用本机别名和相对路径，绝对路径不出后端。"""

    root_key: Identifier = Field(description="授权目录别名")
    relative_path: str = Field(description="Git 仓库的相对位置")


class ScopeRef(IndexReceipt):
    """打开旧范围时直接使用服务端标识，避免重新解析当前分支。"""

    repo_id: Identifier = Field(description="所属仓库快照")
    module: str = Field(description="冻结的模块相对路径")
    profile: Identifier = Field(description="登记的测试配置名")


class ScopeHandoff(Contract):
    """双人联调时核对同一提交与许可清单，复用执行器约定的快照结构。"""

    snapshot: Snapshot = Field(description="生成清单的本机快照，跨机器时以完整提交号核对版本")
    module: str = Field(description="冻结的仓库相对模块目录")
    profile: Identifier = Field(description="双方约定的测试配置名")
    allowed_paths: list[str] = Field(description="仅包含已授权的生产源码相对路径")


class Sample(Contract):
    """本机已存在示例仓库时提供真实的快捷入口。"""

    root_key: Identifier = Field(description="示例根别名")
    relative_path: str = Field(description="示例的相对目录")
    ref: str = Field(description="演示固定版本")
    module: str = Field(description="推荐的核心模块")
    profile: Identifier = Field(description="推荐的测试配置")


class Workspace(Contract):
    """用户可见的工作区，仅返回已授权的记录。"""

    plain_folders: dict[str, list[str]] = Field(default_factory=dict)
    local_repos: dict[str, list[str]] = Field(default_factory=dict)
    profiles: dict[str, str] = Field(description="测试配置名与中文说明")
    repositories: list[SnapshotRef] = Field(description="按登记顺序倒排的快照")
    scopes: list[ScopeRef] = Field(description="可再次打开的模块")
    sample: Sample | None = Field(description="可用的 TiTiler 样本，未准备时为空")


class ModuleOption(Contract):
    """目录中的 Python 生产源码数量，允许以父目录作为模块。"""

    path: str = Field(description="相对仓库根的目录")
    count: int = Field(description="包含下级目录在内的候选生产文件数")


class RepositoryView(SnapshotRef):
    """API-01 登记后和重新打开快照时使用相同字段。"""

    initialized: bool = Field(default=False, description="本次接入已自动创建本地首次提交")
    branch: str | None = Field(description="当前工作区分支，分离 HEAD 时为空")
    file_count: int = Field(description="提交树中的条目总数")
    test_count: int = Field(description="按 pytest 命名约定识别的测试文件数")
    test_dirs: list[str] = Field(description="测试文件所在的目录")
    test_entries: dict[str, str] = Field(description="在固定提交中找到的测试入口")
    test_problems: dict[str, str] = Field(description="不能运行的测试配置及处理方法")
    suggested_profile: Identifier = Field(description="按仓库中已提交的测试入口建议")
    modules: list[ModuleOption] = Field(description="可选模块和生产源码数")


class IndexProgress(IndexDetail):
    """API-11 展示登记信息和真实阻塞原因。"""

    repo_id: Identifier = Field(description="当前快照编号")
    module: str = Field(description="模块相对路径")
    profile: Identifier = Field(description="授权测试配置")
    nodes: list[BaselineNode] = Field(default_factory=list, description="已冻结的逐项测试基线")
    failure_hints: dict[str, list[str]] = Field(default_factory=dict)
    auto_profile: str | None = None
    current_head: str | None = Field(default=None, description="测试失败且本地 HEAD 已变化时返回新提交")
    test_problem: str | None = Field(default=None, description="运行前检查未通过的原因")
    blocker: str | None = Field(description="完整索引暂不可用的原因")


class SourceEntry(Contract):
    """文件标识由服务端按索引和相对路径生成，不允许客户端指定读取路径。"""

    file_id: Identifier | None = Field(description="排除项没有可读取的标识")
    path: str = Field(description="快照相对路径")
    access: Literal["source", "readonly", "excluded"] = Field(description="许可源码、只读上下文或排除项")
    reason: str = Field(description="权限分类或排除原因")
    size: int = Field(ge=0, description="Git 对象字节数")
    error: str | None = Field(default=None, description="解析错误及行号，文件内容仍可查看")


class Preview(Contract):
    """预览可访问的文件及本次实际完成的解析统计。"""

    scope: IndexProgress = Field(description="冻结范围和完整索引状态")
    snapshot: SnapshotRef = Field(description="绑定的原始提交")
    files: list[SourceEntry] = Field(description="选定模块、只读测试和配置文件")
    parsed: int = Field(ge=0, description="解析成功的许可 Python 源码数")
    failed: int = Field(ge=0, description="解析存在异常的许可 Python 源码数")
    outside: int = Field(ge=0, description="未纳入本次查看范围的其余条目数")


class Definition(Contract):
    """限定名和定义行号共同区分嵌套定义及同名符号。"""

    kind: Literal["class", "function", "method", "import"] = Field(description="符号类别")
    name: str = Field(description="定义名或单条导入语句")
    qualified_name: str = Field(description="含父类及外层函数的限定名")
    line_start: int = Field(ge=1, description="起始行，包含装饰器")
    line_end: int = Field(ge=1, description="结束行，含该行")
    definition_line: int = Field(ge=1, description="实际定义所在行，用于点击跳转")


class FilePreview(Contract):
    """只读文件内容，不包含本机路径、模型推断或调用关系。"""

    file: SourceEntry = Field(description="已验证的文件标识和访问范围")
    content: str = Field(description="保留源文件换行的解码文本")
    encoding: str = Field(description="文件原编码")
    symbols: list[Definition] = Field(description="单文件的类、函数和导入列表")
