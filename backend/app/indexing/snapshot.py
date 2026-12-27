"""受限本地 Git 读取。只访问用户预先授权的仓库，不切换分支、不执行目标代码。"""

import os
import re
import stat
import subprocess
from dataclasses import dataclass
from pathlib import Path

from app.api.common import ApiError

# 仅接受常见分支、标签或提交号，不允许提交表达式、路径表达式及选项。
REF = re.compile(r"[\w][\w./+@-]{0,254}")
OBJECT_ID = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")
TIMEOUT = 15  # 单次本地 Git 读取超时，单位秒。


@dataclass(frozen=True)
class Entry:
    """提交树中的一个对象。链接和子模块只能归入排除清单。"""

    path: str  # UTF-8 仓库相对路径
    mode: str  # Git 文件模式
    oid: str  # 对象编号，读取时不拼接用户文件名
    size: int  # 字节数，子模块为 0


def local_folder(root: Path, relative: str, *, repository=False) -> Path:
    """逐层拒绝符号链接、Windows 联接点以及让 Git 回退到父目录的路径。"""
    denied = ApiError(403, "ROOT_DENIED", "仓库不在授权目录内，或路径包含链接")
    parts = relative.split("/")
    if any(part in ("", ".", "..") or part.lower() == ".git" or ":" in part
           or "\\" in part or part.endswith((" ", ".")) for part in parts):
        raise denied
    folder = root
    try:
        # .git 必须是目标目录自己的元数据目录。工作树指针和外部元数据不用于登记。
        for part in (parts + [".git"] if repository else parts):
            folder = folder / part
            if folder.is_symlink() or getattr(folder.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise denied
            if not folder.is_dir() or not folder.resolve(strict=True).is_relative_to(root):
                raise denied
    except (OSError, RuntimeError) as exc:
        raise ApiError(422, "REPOSITORY_UNAVAILABLE", "找不到本地项目，请确认文件夹仍在授权目录下，核对相对路径后刷新项目列表") from exc
    return folder.parent if repository else folder


def local_repository(root: Path, relative: str) -> Path:
    return local_folder(root, relative, repository=True)


def git(folder: Path, *args: str, data: bytes | None = None, error: ApiError | None = None) -> bytes:
    """通过参数数组调用 Git。去掉外部 Git 定向变量，关闭可选写锁与按需网络拉取。"""
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")}
    env.update(
        GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0",
        GIT_NO_REPLACE_OBJECTS="1", GIT_NO_LAZY_FETCH="1", GIT_OPTIONAL_LOCKS="0",
    )
    command = [
        "git", "--no-pager", "--git-dir=.git", "--work-tree=.",
        "-c", "core.fsmonitor=false", "-c", f"core.hooksPath={os.devnull}", *args,
    ]
    try:
        result = subprocess.run(
            command, cwd=folder, env=env, input=data or b"", capture_output=True,
            timeout=TIMEOUT, check=True,
        )
    except subprocess.CalledProcessError as exc:
        # 原始 Git 错误可能包含本机路径，不能直接返回前端。
        raise error or ApiError(409, "SNAPSHOT_UNAVAILABLE", "无法读取固定版本，请确认原提交仍在本机。若已更换仓库，请从首页重新接入") from exc
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ApiError(503, "GIT_UNAVAILABLE", "Git 不可用或读取超时，请检查安装及仓库状态", retryable=True) from exc
    return result.stdout


def resolve_ref(folder: Path, ref: str) -> str:
    """只在登记时把合法引用解析为完整哈希。后续读取不再跟随 HEAD。"""
    bad_ref = ApiError(422, "REF_UNKNOWN", "提交或分支不存在，请确认仓库至少有一次提交，核对分支或标签拼写，或使用 HEAD")
    if not REF.fullmatch(ref) or ".." in ref or "//" in ref:
        raise bad_ref
    revision = git(folder, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}", error=bad_ref)
    result = revision.decode("ascii").strip()
    if not OBJECT_ID.fullmatch(result):
        raise bad_ref
    return result


def branch(folder: Path) -> str | None:
    """当前分支仅用于界面提示，分离 HEAD 时返回空值。"""
    name = git(folder, "rev-parse", "--abbrev-ref", "HEAD").decode("utf-8", "replace").strip()
    return None if name == "HEAD" else name


def dirty(folder: Path) -> bool:
    """检查暂存区、未暂存修改及未跟踪文件，避免把工作区内容当作快照。"""
    # 克隆时 Windows 可能按系统配置生成 CRLF。只带回生效的换行策略，避免误报。
    try:
        value = subprocess.run(
            ["git", "--git-dir=.git", "config", "--get", "core.autocrlf"],
            cwd=folder, capture_output=True, timeout=TIMEOUT,
        ).stdout.strip().lower()
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ApiError(503, "GIT_UNAVAILABLE", "无法核对 Git 换行配置") from exc
    options = ["-c", "core.autocrlf=" + value.decode()] if value in {b"true", b"false", b"input"} else []
    return bool(git(folder, *options, "status", "--porcelain=v1", "-z",
                    "--untracked-files=normal", "--ignore-submodules=all"))


def list_tree(folder: Path, revision: str) -> list[Entry]:
    """按 NUL 分隔记录，避免中文、空格和引号被 Git 自动转义。"""
    if not OBJECT_ID.fullmatch(revision):
        raise ApiError(409, "SNAPSHOT_UNAVAILABLE", "快照记录中的提交号无效")
    output = git(folder, "ls-tree", "--full-tree", "-r", "-z", "-l", revision)
    entries: list[Entry] = []
    for item in output.split(b"\0"):
        if not item:
            continue
        header, raw_path = item.split(b"\t", 1)
        mode, _, oid, length = header.decode("ascii").split()
        try:
            path = raw_path.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ApiError(422, "PATH_ENCODING", "提交包含非 UTF-8 路径，无法可靠显示") from exc
        entries.append(Entry(path, mode, oid, int(length) if length != "-" else 0))
    return entries


def blobs(folder: Path, entries: list[Entry]) -> dict[str, bytes]:
    """批量读取已选文件的原始字节，逐项校对对象、类型和长度。"""
    if not entries:
        return {}
    request = "".join(f"{item.oid}\n" for item in entries).encode("ascii")
    output = git(folder, "cat-file", "--batch", data=request)
    result: dict[str, bytes] = {}
    offset = 0  # 每个 Git 头之后是精确长度的内容和一个换行。
    for item in entries:
        header_end = output.find(b"\n", offset)
        header = f"{item.oid} blob {item.size}".encode("ascii")
        if header_end < 0 or output[offset:header_end] != header:
            raise ApiError(409, "SNAPSHOT_UNAVAILABLE", "快照对象已失效，请核对本机提交")
        start = header_end + 1
        offset = start + item.size + 1
        result[item.path] = output[start:offset - 1]
    return result
