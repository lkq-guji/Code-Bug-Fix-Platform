"""从固定提交生成模块许可清单，预览时以同一套规则再校验。"""

from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path, PurePosixPath

from app.api.common import ApiError
from app.config import TestProfile
from app.domain.workspace import ModuleOption, SourceEntry
from app.indexing.python_tree import decode_source
from app.indexing.snapshot import Entry, blobs

# 针对课程中的单模块限制读取体量，二进制与敏感文件不产生可请求的文件编号。
MAX_FILE = 512 * 1024  # 单个文件上限 512 KiB
MAX_SCOPE = 16 * 1024 * 1024  # 一次预览读取上限 16 MiB
IGNORED = {"__pycache__", "build", "dist", "node_modules", "venv", "vendor", "site-packages"}
CONFIG = {"pyproject.toml", "pytest.ini", "setup.cfg", "tox.ini", "requirements.txt"}
READONLY = {"settings.py", "config.py", "setup.py", "conf.py"}


def test_file(path: str) -> bool:
    """按 pytest 常见命名识别测试文件，测试目录中的其他模块也会被保护。"""
    name = PurePosixPath(path).name.lower()
    return (name.startswith("test_") and name.endswith(".py")) or name.endswith("_test.py")


def classification(item: Entry) -> tuple[str, str]:
    """先处理绝对禁止项，再区分只读测试、配置和可授权的生产源码。"""
    parts = item.path.lower().split("/")
    name = parts[-1]
    if item.mode not in {"100644", "100755"}:
        return "excluded", "链接或子模块"
    if any(part.startswith(".") or part in IGNORED for part in parts):
        return "excluded", "隐藏文件、依赖或构建目录"
    if any(key in name for key in ("secret", "credential", "password", "private_key", "id_rsa")):
        return "excluded", "疑似凭据文件"
    if "\\" in item.path or ":" in item.path or any(ord(c) < 32 for c in item.path):
        return "excluded", "不支持的路径"
    if item.size > MAX_FILE:
        return "excluded", "文件超过 512 KiB"
    if name in CONFIG or name in READONLY:
        return "readonly", "项目配置仅供核对"
    if not name.endswith(".py"):
        return "excluded", "非 Python 源码"
    if {"test", "tests", "testing"} & set(parts[:-1]) or name == "conftest.py" or test_file(item.path):
        return "readonly", "测试源码不可修改"
    return "source", "许可范围内的 Python 源码"


def modules(tree: list[Entry]) -> list[ModuleOption]:
    """从文件向上累计候选数，避免列出不含生产代码的目录。"""
    counts: Counter[str] = Counter()
    for item in tree:
        if classification(item)[0] != "source":
            continue
        if "/" not in item.path:
            counts["."] += 1
        for directory in PurePosixPath(item.path).parents:
            if directory != PurePosixPath("."):
                counts[directory.as_posix()] += 1
    return [ModuleOption(path=path, count=counts[path]) for path in sorted(counts)]


def file_id(index_id: str, path: str) -> str:
    """同一相对路径在不同范围内使用不同标识，客户端不能提交任意路径。"""
    return sha256(f"{index_id}\0{path}".encode()).hexdigest()[:32]


@dataclass(frozen=True)
class Document:
    """仅在本次请求期间持有已经解码的文本。"""

    info: SourceEntry  # 页面可见的权限和原因
    text: str = ""  # 保留原始换行
    encoding: str = ""  # 实际使用的解码方式


def select_files(tree: list[Entry], module: str, profile: TestProfile) -> list[tuple[Entry, str, str]]:
    """只展示模块、指定的测试目录和祖先项目配置。仓库其他目录不默认开放。"""
    selected = []
    parents = {d.as_posix() for d in PurePosixPath(module).parents}
    for item in tree:
        path = PurePosixPath(item.path)
        internal = "/" not in item.path if module == "." else item.path.startswith(module + "/")
        test = item.path.startswith(profile.tests + "/")
        if profile.entry == "auto_tests" and test_file(item.path):
            test = True
        config = path.name in CONFIG and path.parent.as_posix() in parents
        if not (internal or test or config):
            continue
        if internal and item.mode == "120000":
            raise ApiError(422, "LINK_IN_SCOPE", "模块内含符号链接，请选择不含链接的子目录")
        access, reason = classification(item)
        # 即使配置中的测试目录使用非标准名字，也不能把其中的文件授予写权限。
        if test and access == "source":
            access, reason = "readonly", "测试目录只读"
        selected.append((item, access, reason))
    return selected


def documents(folder: Path, tree: list[Entry], module: str, profile: TestProfile,
              index_id: str, *, only: str | None = None) -> list[Document]:
    """冻结时检查全部候选；单文件请求只为匹配的文件读取对象。"""
    selected = select_files(tree, module, profile)
    if only:
        selected = [row for row in selected if file_id(index_id, row[0].path) == only and row[1] != "excluded"]
        if not selected:
            raise ApiError(404, "FILE_UNKNOWN", "该文件不存在或不在授权范围内")
    readable = [item for item, access, _ in selected if access != "excluded"]
    if len(readable) > 1200 or sum(item.size for item in readable) > MAX_SCOPE:
        raise ApiError(422, "SCOPE_TOO_LARGE", "文件过多或超过 16 MiB，请缩小模块或测试目录")
    contents = blobs(folder, readable)
    result: list[Document] = []
    for item, access, reason in selected:
        decoded = None
        if access != "excluded":
            decoded = decode_source(contents[item.path], python=item.path.lower().endswith(".py"))
            if decoded is None:
                access, reason = "excluded", "二进制内容或不支持的文本编码"
        info = SourceEntry(
            file_id=file_id(index_id, item.path) if decoded else None, path=item.path,
            access=access, reason=reason, size=item.size,
        )
        result.append(Document(info, *decoded) if decoded else Document(info))
    return result
