"""普通项目只在维护者主动登记时建仓。先在临时目录完成提交，再移入元数据。"""
import ast
import os
import re
import stat
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock

from app.api.common import ApiError
from app.indexing import scope, snapshot

_LOCK = Lock()
_SKIP = scope.IGNORED | {"env", "dist", "htmlcov", "site-packages", "secrets", "credentials"}
_PRIVATE = re.compile(r"(?i)(secret|password|passwd|credential|token|api[_-]?key|private[_-]?key|id_rsa)")
_LITERAL = re.compile(
    rb"""(?i)-----BEGIN [A-Z ]*PRIVATE KEY-----|(?:password|passwd|secret|token|api[_-]?key|access[_-]?key)\s*['"]?\s*[:=]\s*['"][^'"\r\n]+|(?:gh[pousr]_|sk-)[a-zA-Z0-9_-]{20,}"""
)


def has_git(folder):
    # 文件型 .git、损坏链接和空仓库都不能当作新项目覆盖。
    return os.path.lexists(folder / ".git")


def available(root, folder):
    for parent in folder.parents:
        if has_git(parent):
            return False
        if parent == root:
            break
    return (not folder.name.startswith(".") and folder.name.lower() not in _SKIP
            and not (folder / "pyvenv.cfg").exists()
            and not ((folder / "HEAD").exists() and (folder / "objects").is_dir()))


def candidates(folder, excluded):
    pending = [folder]
    seen = 0
    while pending:
        directory = pending.pop()
        for path in directory.iterdir():
            seen += 1
            if seen > 25000:
                raise ApiError(422, "PROJECT_LARGE", "目录项目过多，请选择更小的 Python 项目。")
            name = path.name.lower()
            if name.endswith(".py"):
                excluded.add(path.relative_to(folder).as_posix())
            if (name.startswith(".") and name != ".gitignore" or name in _SKIP
                    or _PRIVATE.search(name) or any(ord(c) < 32 for c in name)):
                continue
            info = path.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                if name == ".gitignore":
                    raise ApiError(422, "IGNORE_INVALID", "忽略规则文件为链接，请换成普通文件后重新接入。")
                continue
            if stat.S_ISDIR(info.st_mode):
                if not has_git(path) and not (path / "pyvenv.cfg").exists():
                    pending.append(path)
                continue
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                if name == ".gitignore":
                    raise ApiError(422, "IGNORE_INVALID", "无法核对忽略规则，请使用独立的 .gitignore 文件。")
                continue
            if not (name.endswith(".py") or name in scope.CONFIG or name == ".gitignore"):
                continue
            if info.st_size > scope.MAX_FILE:
                if name == ".gitignore":
                    raise ApiError(422, "IGNORE_LARGE", "忽略规则文件过大，请先手动建立仓库。")
                continue
            yield path


def documented_defaults(folder):
    """只识别项目说明中单独列出的初始登录值，不以任意文本包含关系放行。"""
    readme = folder / "README.md"
    if not readme.exists():
        return set()
    info = readme.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > scope.MAX_FILE
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        return set()
    lines = readme.read_text(encoding="utf8", errors="replace")
    return {m.encode() for m in re.findall(r"(?im)^[ \t]*(?:默认密码|密码|default password)[：:][ \t]*([^ \t\r\n]{1,32})[ \t]*$", lines)}


def sensitive(data, defaults):
    # 仅例外处理说明书中明确给出的 login_password 字典默认值。密钥格式仍独立检查。
    if defaults and not re.search(rb"-----BEGIN .*PRIVATE KEY|gh[pousr]_|github_pat_|sk-|AKIA[0-9A-Z]{16}", data):
        data = re.sub(rb"""["']login_password["']\s*:\s*["']([^'"\r\n]+)["']""",
                      lambda m: b"" if m[1] in defaults else m[0], data)
    return bool(_LITERAL.search(data))


def check_imports(stage, entries, excluded):
    """拒绝已知被排除的本地导入。第三方包是否可用交给测试环境判断。"""
    paths = {entry.path for entry in entries}
    missing = {name[:-3].replace("/", "."): name for name in excluded if name.endswith(".py") and name not in paths}
    if not missing:
        return
    for path in sorted(paths):
        if not path.endswith(".py"):
            continue
        try:
            tree = ast.parse((stage / path).read_bytes())
        except (SyntaxError, ValueError, RecursionError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports = [item.name for item in node.names]
            elif isinstance(node, ast.ImportFrom):
                prefix = path.split("/")[:-node.level] if node.level else []
                module = ".".join(prefix + ([node.module] if node.module else []))
                imports = [module, *(f"{module}.{item.name}" for item in node.names)]
            else:
                continue
            for name in imports:
                file = missing.get(name) or missing.get("src." + name)
                if file:
                    raise ApiError(422, "MISSING_PROJECT_SOURCE",
                                   f"未创建仓库。{path} 第 {node.lineno} 行依赖 {file}，该文件未纳入快照。"
                                   "请检查忽略规则、敏感配置和文件大小，处理后重新接入。")


def initialize(root: Path, relative: str, ref: str):
    with _LOCK:
        folder = snapshot.local_folder(root, relative)
        if has_git(folder):
            return False
        if ref not in {"HEAD", "main"}:
            raise ApiError(422, "REF_UNKNOWN", "普通项目首次接入请使用 HEAD 或 main。")
        if not available(root, folder):
            raise ApiError(422, "PROJECT_NESTED", "请选择独立的项目目录，已有 Git 仓库请从仓库根目录接入。")
        try:
            with TemporaryDirectory(dir=folder.parent, prefix=".platform-init-") as temp:
                stage = Path(temp)
                total = 0
                defaults = documented_defaults(folder)
                excluded = set()
                for path in candidates(folder, excluded):
                    data = path.read_bytes()
                    if b"\0" in data or sensitive(data, defaults if path.suffix == ".py" else set()):
                        if path.name == ".gitignore":
                            raise ApiError(422, "IGNORE_INVALID", "无法安全读取忽略规则，请先手动建立仓库。")
                        continue
                    total += len(data)
                    if total > 32 * 1024 * 1024:
                        raise ApiError(422, "PROJECT_LARGE", "待提交文件超过 32 MiB，请缩小范围或自行建立仓库。")
                    dest = stage / path.relative_to(folder)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(data)
                error = ApiError(409, "INIT_FAILED", "未能创建本地 Git 提交，请检查目录权限及 Git 配置。")
                def git(*args):
                    return snapshot.git(stage, *args, error=error)
                git("init", "--quiet", "--template=", "-b", "main")
                git("add", "-A", "--", ".")
                git("-c", "user.name=Local Platform", "-c", "user.email=local@platform.invalid",
                    "commit", "--quiet", "--allow-empty", "-m", "Initial local Python project snapshot")
                entries = snapshot.list_tree(stage, snapshot.resolve_ref(stage, "HEAD"))
                check_imports(stage, entries, excluded)
                if not scope.modules(entries):
                    raise ApiError(422, "NO_PYTHON", "未找到可接入的 Python 源码，请检查忽略规则、敏感信息及项目目录。")
                if snapshot.local_folder(root, relative) != folder or has_git(folder):
                    raise error
                (stage / ".git").rename(folder / ".git")
                return True
        except OSError as exc:
            raise ApiError(409, "INIT_IO", "无法创建本地仓库，请检查目录读写权限并重试。") from exc
