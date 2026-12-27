"""补丁静态校验：严格解析统一差异，只在新工作树试应用并核对函数边界。"""

from __future__ import annotations

import ast
import json
import re
import sqlite3
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path, PurePosixPath

from app.config import Settings
from app.runner.contracts import PatchCheck, Snapshot, TargetSymbol, ValidationResult
from app.runner.errors import RunnerError
from app.runner.runtime import RunnerRuntime
from app.runner.worktree import IsolatedWorktree, run_git
from app.storage import connect

MAX_CHANGED_LINES = 120
_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(?: .*)?$")
_INDEX = re.compile(r"^index [0-9a-fA-F]+\.\.[0-9a-fA-F]+(?: [0-7]{6})?$")
_PATCH_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_DENIED_NAMES = {"conftest.py", "pytest.ini", "pyproject.toml", "setup.cfg", "tox.ini"}


@dataclass(frozen=True)
class _Hunk:
    """一个已核实计数的差异块，保留旧文件删除行和新文件新增行。"""

    old_start: int
    old_count: int
    new_start: int
    new_count: int
    removed: tuple[int, ...]
    added: tuple[int, ...]


@dataclass(frozen=True)
class _ParsedDiff:
    """单文件统一差异的受控视图，扩展头在解析阶段即被拒绝。"""

    path: str
    hunks: tuple[_Hunk, ...]

    @property
    def changed_lines(self) -> int:
        return sum(len(hunk.added) + len(hunk.removed) for hunk in self.hunks)


class _Rejected(Exception):
    """携带一项公开检查结果，用于整份补丁立即拒绝。"""

    def __init__(self, name: str, message: str, *, path: str | None = None, line: int | None = None) -> None:
        super().__init__(message)
        self.check = PatchCheck(name=name, passed=False, message=message, path=path, line=line)


@dataclass(frozen=True)
class _Function:
    """AST 中一个具名函数的限定名及闭区间行范围。"""

    qualified_name: str
    line_start: int
    line_end: int


class _FunctionCollector(ast.NodeVisitor):
    """按模块、类和嵌套函数上下文收集限定名，避免仅凭函数短名匹配。"""

    def __init__(self, module: str) -> None:
        self.module = module
        self.stack: list[str] = []
        self.functions: list[_Function] = []

    def _function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        parts = [self.module, *self.stack, node.name]
        self.functions.append(_Function(".".join(parts), node.lineno, node.end_lineno or node.lineno))
        self.stack.append(node.name)
        self.generic_visit(node)
        self.stack.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._function(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._function(node)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.stack.append(node.name)
        self.generic_visit(node)
        self.stack.pop()


def _normalise_repo_path(value: str, *, check: str, allow_whitespace: bool = False) -> str:
    """拒绝绝对路径、反斜杠、空组件和上级目录，返回仓库相对 POSIX 路径。"""
    if not isinstance(value, str) or not value or "\x00" in value or "\\" in value:
        raise _Rejected(check, "路径必须是仓库相对的 POSIX 路径")
    if value.startswith("/") or re.match(r"^[A-Za-z]:", value) or any(ord(char) < 32 for char in value):
        raise _Rejected(check, "禁止绝对路径或控制字符")
    parts = value.split("/")
    if any(part in {"", ".", ".."} for part in parts) or value.endswith("/"):
        raise _Rejected(check, "路径包含空组件或上级目录")
    if not allow_whitespace and any(char.isspace() for char in value):
        raise _Rejected(check, "差异路径包含空白，无法可靠解析")
    return PurePosixPath(*parts).as_posix()


def _is_test_or_config(path: str) -> bool:
    """首版只接受生产 Python 源码，测试目录和常见配置均不进入校验白名单。"""
    pure = PurePosixPath(path)
    lowered = [part.lower() for part in pure.parts]
    name = lowered[-1]
    if any(part in {"test", "tests", "__tests__"} for part in lowered[:-1]):
        return True
    if name in _DENIED_NAMES or name.startswith("test_") or name.endswith("_test.py"):
        return True
    return pure.suffix != ".py"


def _header_path(line: str, prefix: str, check: str) -> str:
    """解析 ---/+++ 路径，拒绝 /dev/null、引用路径和文件增删。"""
    candidate = line[len(prefix):]
    if not candidate or candidate == "/dev/null" or candidate.startswith('"'):
        raise _Rejected(check, "补丁不得新增、删除文件或使用不可靠的引用路径")
    expected = "a/" if prefix.startswith("---") else "b/"
    if not candidate.startswith(expected):
        raise _Rejected(check, "统一差异路径必须使用标准 a/ 与 b/ 前缀")
    return _normalise_repo_path(candidate[len(expected):], check=check)


def _parse_diff(diff: str) -> _ParsedDiff:
    """逐行解析单个 Git 统一差异，任何扩展头、格式偏差或计数不符都拒绝。"""
    if not isinstance(diff, str) or not diff.strip():
        raise _Rejected("diff_format", "补丁正文不能为空")
    if "\x00" in diff:
        raise _Rejected("diff_format", "补丁包含空字节")
    # 只把 CRLF 规范为解析用 LF；摘要仍绑定调用方传入的原始字节。
    parse_text = diff.replace("\r\n", "\n")
    if "\r" in parse_text:
        raise _Rejected("diff_format", "补丁包含不支持的单独回车字符")
    lines = parse_text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    if not lines:
        raise _Rejected("diff_format", "补丁正文不能为空")

    index = 0
    declared_path: str | None = None
    if lines[index].startswith("diff --git "):
        tokens = lines[index].split(" ")
        if len(tokens) != 4 or not tokens[2].startswith("a/") or not tokens[3].startswith("b/"):
            raise _Rejected("diff_format", "无法可靠解析 diff --git 路径")
        old = _normalise_repo_path(tokens[2][2:], check="diff_format")
        new = _normalise_repo_path(tokens[3][2:], check="diff_format")
        if old != new:
            raise _Rejected("diff_format", "禁止改名或复制文件")
        declared_path = old
        index += 1
        if index < len(lines) and _INDEX.fullmatch(lines[index]):
            index += 1

    if index >= len(lines) or not lines[index].startswith("--- "):
        raise _Rejected("diff_format", "缺少单文件统一差异的旧路径头")
    old_path = _header_path(lines[index], "--- ", "diff_format")
    index += 1
    if index >= len(lines) or not lines[index].startswith("+++ "):
        raise _Rejected("diff_format", "缺少单文件统一差异的新路径头")
    new_path = _header_path(lines[index], "+++ ", "diff_format")
    index += 1
    if old_path != new_path or (declared_path is not None and declared_path != old_path):
        raise _Rejected("diff_format", "新旧路径或 diff --git 声明不一致")
    if index >= len(lines) or not lines[index].startswith("@@ "):
        raise _Rejected("diff_format", "补丁必须包含至少一个标准差异块")

    hunks: list[_Hunk] = []
    previous_old_end = -1
    while index < len(lines):
        match = _HUNK.fullmatch(lines[index])
        if match is None:
            raise _Rejected("diff_format", "差异块头格式不受支持，或补丁包含多个文件", path=old_path)
        old_start = int(match.group(1))
        old_count = int(match.group(2)) if match.group(2) is not None else 1
        new_start = int(match.group(3))
        new_count = int(match.group(4)) if match.group(4) is not None else 1
        if (old_count and old_start < 1) or (new_count and new_start < 1):
            raise _Rejected("diff_format", "差异块起始行号无效", path=old_path)
        if (old_count == 0 and old_start < 0) or (new_count == 0 and new_start < 0):
            raise _Rejected("diff_format", "差异块起始行号无效", path=old_path)
        if old_count and old_start < previous_old_end:
            raise _Rejected("diff_format", "差异块范围重叠或顺序错误", path=old_path)
        previous_old_end = old_start + old_count
        index += 1
        old_remaining, new_remaining = old_count, new_count
        old_line, new_line = old_start, new_start
        removed: list[int] = []
        added: list[int] = []
        saw_content = False
        while old_remaining > 0 or new_remaining > 0:
            if index >= len(lines):
                raise _Rejected("diff_format", "差异块正文少于头部声明的行数", path=old_path, line=old_line)
            body = lines[index]
            if body.startswith("\\"):
                if not saw_content or body != "\\ No newline at end of file":
                    raise _Rejected("diff_format", "差异块包含未知的反斜杠元数据", path=old_path, line=old_line)
                index += 1
                continue
            if not body:
                raise _Rejected("diff_format", "差异块正文行缺少前缀", path=old_path, line=old_line)
            marker = body[0]
            if marker == " ":
                if old_remaining <= 0 or new_remaining <= 0:
                    raise _Rejected("diff_format", "上下文行数超过差异块声明", path=old_path, line=old_line)
                old_line += 1
                new_line += 1
                old_remaining -= 1
                new_remaining -= 1
            elif marker == "-":
                if old_remaining <= 0:
                    raise _Rejected("diff_format", "删除行数超过差异块声明", path=old_path, line=old_line)
                removed.append(old_line)
                old_line += 1
                old_remaining -= 1
            elif marker == "+":
                if new_remaining <= 0:
                    raise _Rejected("diff_format", "新增行数超过差异块声明", path=old_path, line=new_line)
                added.append(new_line)
                new_line += 1
                new_remaining -= 1
            else:
                raise _Rejected("diff_format", "差异块包含无法识别的前缀", path=old_path, line=old_line)
            saw_content = True
            index += 1
        # 文件末尾无换行标记可能挂在最后一个旧行或新行之后。
        while index < len(lines) and lines[index] == "\\ No newline at end of file":
            index += 1
        hunks.append(_Hunk(old_start, old_count, new_start, new_count, tuple(removed), tuple(added)))

    parsed = _ParsedDiff(old_path, tuple(hunks))
    if parsed.changed_lines == 0:
        raise _Rejected("diff_format", "补丁没有实际增删行", path=old_path)
    return parsed


def _module_name(path: str) -> str:
    """由相对文件路径生成 Python 模块限定名前缀。"""
    pure = PurePosixPath(path)
    parts = list(pure.parts[:-1])
    if pure.stem != "__init__":
        parts.append(pure.stem)
    return ".".join(parts)


def _functions(source: bytes, path: str) -> list[_Function]:
    """解析源码并收集带上下文的函数定义；语法错误交由调用方分类。"""
    tree = ast.parse(source, filename=path)
    collector = _FunctionCollector(_module_name(path))
    collector.visit(tree)
    return collector.functions


def _matching_target(
    functions: Sequence[_Function], target: TargetSymbol, *, exact_range: bool = True,
) -> _Function | None:
    """限定名必须唯一；修改前核对原范围，修改后允许函数因合法增删行而移动。"""
    matches = [item for item in functions if item.qualified_name == target.qualified_name]
    if len(matches) != 1:
        return None
    found = matches[0]
    if exact_range and (found.line_start, found.line_end) != (target.line_start, target.line_end):
        return None
    return found


def _resolve_repository(
    runtime: RunnerRuntime, db: sqlite3.Connection, snapshot: Snapshot, allowed_paths: Sequence[str],
) -> tuple[Path, tuple[str, ...]]:
    """核对快照、索引、授权清单与受信根目录，返回实际只读源仓库路径。"""
    row = db.execute(
        """
        SELECT r.root_key, r.relative_path, r.revision, i.scope_id, i.allowed_paths, i.status
        FROM repositories AS r JOIN indexes_registry AS i ON i.repo_id = r.repo_id
        WHERE r.repo_id = ? AND i.index_id = ?
        """,
        (snapshot.repo_id, snapshot.index_id),
    ).fetchone()
    if row is None or row["revision"] != snapshot.revision or row["scope_id"] != snapshot.scope_id:
        raise _Rejected("snapshot_binding", "快照与数据库登记的仓库版本、索引或范围不一致")
    if row["status"] != "ready":
        raise _Rejected("snapshot_binding", "对应索引尚未就绪，不能开始补丁校验")
    try:
        stored = json.loads(row["allowed_paths"])
    except (TypeError, json.JSONDecodeError) as exc:
        raise _Rejected("snapshot_binding", "数据库中的授权路径清单无法解析") from exc
    if not isinstance(stored, list) or not all(isinstance(item, str) for item in stored):
        raise _Rejected("snapshot_binding", "数据库中的授权路径清单格式错误")
    supplied = tuple(_normalise_repo_path(item, check="scope") for item in allowed_paths)
    if len(set(supplied)) != len(supplied) or set(supplied) != set(stored):
        raise _Rejected("snapshot_binding", "传入的授权路径与冻结清单不一致")
    root_value = runtime.config.roots.get(row["root_key"])
    if root_value is None:
        raise _Rejected("runner_config", "执行器尚未登记该仓库的受信根目录")
    root = root_value.expanduser().resolve()
    relative_raw = str(row["relative_path"])
    relative: str | None
    try:
        relative = _normalise_repo_path(relative_raw.replace("\\", "/"), check="runner_config", allow_whitespace=True)
    except _Rejected:
        if relative_raw in {".", ""}:
            relative = None
        else:
            raise
    repository = (root if relative is None else root / Path(*PurePosixPath(relative).parts)).resolve()
    if not repository.is_relative_to(root) or not repository.is_dir():
        raise _Rejected("runner_config", "受信根目录下的仓库不存在或不安全")
    return repository, tuple(sorted(supplied))


def _inspect_applied(
    worktree: IsolatedWorktree,
    parsed: _ParsedDiff,
    target: TargetSymbol,
    raw_diff: bytes,
) -> list[PatchCheck]:
    """在已创建工作树中完成目标、预检、实际差异、语法和边界复核。"""
    checks: list[PatchCheck] = []
    source_path = worktree.path / Path(*PurePosixPath(parsed.path).parts)
    try:
        resolved_source = source_path.resolve(strict=True)
    except OSError as exc:
        raise _Rejected("target_before", "目标源码在固定提交中不存在", path=parsed.path) from exc
    if not resolved_source.is_relative_to(worktree.path.resolve()) or source_path.is_symlink() or not resolved_source.is_file():
        raise _Rejected("target_before", "目标源码不是工作树内的普通文件", path=parsed.path)
    original = resolved_source.read_bytes()
    try:
        before_functions = _functions(original, parsed.path)
    except (SyntaxError, ValueError) as exc:
        line = getattr(exc, "lineno", None) or 1
        raise _Rejected("target_before", "原始源码无法解析，不能确认目标函数", path=parsed.path, line=line) from exc
    before_target = _matching_target(before_functions, target)
    if before_target is None:
        raise _Rejected("target_before", "固定提交中的目标限定名或定义范围与确认值不一致", path=parsed.path, line=target.line_start)
    checks.append(PatchCheck(name="target_before", passed=True, message="已确认原始目标函数", path=parsed.path, line=target.line_start))

    checked = run_git(worktree.path, ["apply", "--check", "--whitespace=nowarn", "-"], input_bytes=raw_diff)
    if checked.returncode != 0:
        raise _Rejected("apply_check", "补丁与当前版本不匹配。请核对路径、原文和上下文行，或根据当前版本重新生成。", path=parsed.path)
    checks.append(PatchCheck(name="apply_check", passed=True, message="临时副本预检通过", path=parsed.path))

    applied = run_git(worktree.path, ["apply", "--whitespace=nowarn", "-"], input_bytes=raw_diff)
    if applied.returncode != 0:
        raise _Rejected("apply", "补丁应用到临时副本失败", path=parsed.path)

    # 以 Git 的实际结果为准，核对文件集合、模式、增删计数和空白错误。
    # 状态查询不更新 Git 索引，避免与后台刷新争用锁。使用 NUL 分隔保留中文路径。
    status = run_git(worktree.path, ["--no-optional-locks", "status", "--porcelain=v1", "-z", "--untracked-files=all"])
    if status.returncode != 0:
        stderr = status.stderr.lower()
        reason = "无法读取临时副本状态"
        if status.returncode in {130, -2, 0xC000013A, -1073741510}:
            reason = "Git 读取临时副本时被中断"
        elif b"index.lock" in stderr:
            reason = "临时副本的 Git 索引正被占用"
        elif b"permission denied" in stderr or b"access is denied" in stderr:
            reason = "Git 无权读取临时副本"
        raise _Rejected("worktree", f"{reason}（Git 退出码 {status.returncode}）", path=parsed.path)
    status_lines = [line for line in status.stdout.decode("utf-8", "replace").split("\0") if line]
    if len(status_lines) != 1 or status_lines[0][:2] not in {" M", "M "} or status_lines[0][3:] != parsed.path:
        raise _Rejected("actual_diff", "实际修改文件集合与唯一授权路径不一致", path=parsed.path)

    raw_summary = run_git(worktree.path, ["-c", "core.quotepath=false", "diff", "--raw", "--no-renames", "--no-ext-diff", "--no-color"])
    if raw_summary.returncode != 0:
        raise _Rejected("worktree", f"Git 无法读取临时副本差异（退出码 {raw_summary.returncode}）", path=parsed.path)
    raw_lines = [line for line in raw_summary.stdout.decode("utf-8", "replace").splitlines() if line]
    if len(raw_lines) != 1 or "\t" not in raw_lines[0]:
        raise _Rejected("actual_diff", "实际差异不是单个修改文件", path=parsed.path)
    raw_meta, raw_path = raw_lines[0].split("\t", 1)
    fields = raw_meta.lstrip(":").split()
    if raw_path != parsed.path or len(fields) < 5 or fields[0] != fields[1] or fields[-1] != "M":
        raise _Rejected("actual_diff", "实际差异包含模式或状态变化", path=parsed.path)

    numstat = run_git(worktree.path, ["-c", "core.quotepath=false", "diff", "--numstat", "--no-renames", "--no-ext-diff", "--no-color"])
    if numstat.returncode != 0:
        raise _Rejected("worktree", f"Git 无法核对增删行数（退出码 {numstat.returncode}）", path=parsed.path)
    count_lines = [line for line in numstat.stdout.decode("utf-8", "replace").splitlines() if line]
    if len(count_lines) != 1:
        raise _Rejected("actual_diff", "实际差异行统计不唯一", path=parsed.path)
    columns = count_lines[0].split("\t")
    if len(columns) != 3 or columns[2] != parsed.path or not columns[0].isdigit() or not columns[1].isdigit():
        raise _Rejected("actual_diff", "实际差异为二进制或无法核实行数", path=parsed.path)
    actual_added, actual_removed = int(columns[0]), int(columns[1])
    declared_added = sum(len(hunk.added) for hunk in parsed.hunks)
    declared_removed = sum(len(hunk.removed) for hunk in parsed.hunks)
    if (actual_added, actual_removed) != (declared_added, declared_removed):
        raise _Rejected("actual_diff", "实际差异行数与解析结果不一致", path=parsed.path)
    whitespace = run_git(worktree.path, ["diff", "--check"])
    if whitespace.returncode != 0:
        # Git 检出格式问题时返回 2 并给出行号。进程中断走临时副本重验。
        location = re.search(rb":(\d+):", whitespace.stdout.split(b"\n", 1)[0])
        if whitespace.returncode == 2 and location:
            line = int(location.group(1))
            raise _Rejected("actual_diff", f"第 {line} 行存在空白或冲突标记，请核对补丁",
                            path=parsed.path, line=line)
        raise _Rejected("worktree", f"Git 未完成差异检查（退出码 {whitespace.returncode}），请重新检查原补丁",
                        path=parsed.path)
    checks.append(PatchCheck(name="actual_diff", passed=True, message="实际差异仅包含唯一目标文件的声明改动", path=parsed.path))

    updated = source_path.read_bytes()
    try:
        after_functions = _functions(updated, parsed.path)
    except SyntaxError as exc:
        raise _Rejected("syntax", "应用后的 Python 源码存在语法错误", path=parsed.path, line=exc.lineno or 1) from exc
    except ValueError as exc:
        raise _Rejected("syntax", "应用后的源码无法解析", path=parsed.path, line=1) from exc
    checks.append(PatchCheck(name="syntax", passed=True, message="应用后的源码通过 AST 语法解析", path=parsed.path))

    after_target = _matching_target(after_functions, target, exact_range=False)
    if after_target is None:
        raise _Rejected("target_after", "修改后无法唯一确认原目标函数", path=parsed.path, line=target.line_start)
    checks.append(PatchCheck(name="target_after", passed=True, message="修改后仍唯一为同一限定名函数", path=parsed.path, line=after_target.line_start))
    for removed_line in sorted(line for hunk in parsed.hunks for line in hunk.removed):
        if not before_target.line_start <= removed_line <= before_target.line_end:
            raise _Rejected("function_scope", "删除内容超出了所选函数。请仅保留该函数内的修改。", path=parsed.path, line=removed_line)
    for added_line in sorted(line for hunk in parsed.hunks for line in hunk.added):
        if not after_target.line_start <= added_line <= after_target.line_end:
            raise _Rejected("function_scope", "新增内容超出了所选函数。请核对缩进和修改位置。", path=parsed.path, line=added_line)
    checks.append(PatchCheck(
        name="function_scope", passed=True, message="全部变更位于确认的目标函数内",
        path=parsed.path, line=after_target.line_start,
    ))
    return checks


def _patch_identifier(snapshot: Snapshot, target: TargetSymbol, digest: str) -> str:
    """为新登记制品分配不透明编号；内容绑定由快照、目标和 sha256 单独承担。

    制品表以 artifact_id 为全局主键，同一补丁用于不同轮次时也必须能分别留档。
    组长已有编号时可通过 patch_id 关键字沿用，重新核验已有制品时同样沿用。
    """
    return "patch_" + uuid.uuid4().hex[:32]


def validate_patch(
    snapshot: Snapshot,
    allowed_paths: Sequence[str],
    target_symbol: TargetSymbol,
    diff: str,
    *,
    runtime: RunnerRuntime | None = None,
    db: sqlite3.Connection | None = None,
    patch_id: str | None = None,
) -> ValidationResult:
    """初次生成、手动重查和运行前复核都用相同的校验与重试规则。"""
    def check():
        return _validate_once(snapshot, allowed_paths, target_symbol, diff, runtime=runtime, db=db, patch_id=patch_id)

    result = check()
    failures = [item for item in result.checks if not item.passed]
    if failures and all(item.name in {"worktree", "cleanup"} for item in failures):
        # 在全新的临时副本中重做所有检查，不能直接在已应用的副本上重放补丁。
        time.sleep(0.25)
        return check()
    return result


def _validate_once(
    snapshot: Snapshot,
    allowed_paths: Sequence[str],
    target_symbol: TargetSymbol,
    diff: str,
    *,
    runtime: RunnerRuntime | None = None,
    db: sqlite3.Connection | None = None,
    patch_id: str | None = None,
) -> ValidationResult:
    """校验一份统一差异；仅当路径、应用、实际差异、AST 和范围全部通过才接受。"""
    active_runtime = runtime or RunnerRuntime.from_settings(Settings())
    raw = diff.encode("utf-8", "surrogatepass") if isinstance(diff, str) else str(diff).encode("utf-8")
    digest = sha256(raw).hexdigest()
    checks: list[PatchCheck] = []
    accepted = False
    final_patch_id: str | None = None

    def result() -> ValidationResult:
        return ValidationResult(
            snapshot=snapshot, target_symbol=target_symbol, patch_id=final_patch_id,
            sha256=digest, passed=accepted, checks=tuple(checks),
        )

    try:
        parsed = _parse_diff(diff)
    except _Rejected as exc:
        checks.append(exc.check)
        return result()
    checks.append(PatchCheck(name="diff_format", passed=True, message="统一差异格式与行数声明一致", path=parsed.path))

    try:
        if _is_test_or_config(parsed.path):
            raise _Rejected("scope", "禁止修改测试、配置或非 Python 生产源码", path=parsed.path)
        target_path = _normalise_repo_path(target_symbol.path, check="scope")
        normalised_allowed = tuple(_normalise_repo_path(item, check="scope") for item in allowed_paths)
        if parsed.path not in normalised_allowed or target_path != parsed.path:
            raise _Rejected("scope", "补丁文件与所选函数或授权目录不匹配。请重新选择目标或更正补丁路径。", path=parsed.path)
        checks.append(PatchCheck(name="scope", passed=True, message="路径属于唯一确认的生产源码", path=parsed.path))
        if parsed.changed_lines > MAX_CHANGED_LINES:
            raise _Rejected("change_size", f"增删合计超过 {MAX_CHANGED_LINES} 行上限", path=parsed.path)
        checks.append(PatchCheck(
            name="change_size", passed=True, message=f"增删合计 {parsed.changed_lines} 行，未超过 {MAX_CHANGED_LINES} 行",
            path=parsed.path,
        ))

        owns_db = db is None
        connection = db if db is not None else connect(active_runtime.db_path)
        try:
            repository, _ = _resolve_repository(active_runtime, connection, snapshot, allowed_paths)
        except sqlite3.DatabaseError as exc:
            raise _Rejected("snapshot_binding", "平台数据库尚不可用于核对快照") from exc
        finally:
            if owns_db:
                connection.close()
        checks.append(PatchCheck(name="snapshot_binding", passed=True, message="快照、索引和授权清单与数据库一致", path=parsed.path))

        try:
            with IsolatedWorktree(repository, active_runtime.worktree_root, snapshot.revision, prefix="validate") as worktree:
                try:
                    checks.extend(_inspect_applied(worktree, parsed, target_symbol, raw))
                except _Rejected as exc:
                    checks.append(exc.check)
                cleanup = worktree.cleanup_report or worktree.cleanup()
                if cleanup.cleaned:
                    checks.append(PatchCheck(name="cleanup", passed=True, message="校验工作树已释放"))
                else:
                    checks.append(PatchCheck(name="cleanup", passed=False, message=f"临时副本清理未完成（{cleanup.reason}），请重新检查原补丁"))
        except RunnerError as exc:
            checks.append(PatchCheck(name="worktree", passed=False, message=exc.message, path=parsed.path))

        if patch_id is not None and not _PATCH_ID.fullmatch(patch_id):
            raise _Rejected("artifact", "补丁制品编号不符合服务端标识规则")
        accepted = bool(checks) and all(item.passed for item in checks)
        if accepted:
            final_patch_id = patch_id or _patch_identifier(snapshot, target_symbol, digest)
        return result()
    except _Rejected as exc:
        checks.append(exc.check)
        return result()
