"""为基线和补丁执行创建可核实、可释放的 detached Git worktree。

原仓库工作区始终只读。每个目录使用随机归属标识，清理时只移除本次登记的
路径；释放失败保留目录和原因，绝不递归猜测其他任务目录的归属。
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from collections.abc import Iterable

from app.runner.errors import RunnerError

# Git 子进程不继承凭据或交互提示；参数始终以数组传递，不经过 shell。
_GIT_ENV_KEYS = ("PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP")


def _git_env() -> dict[str, str]:
    """移除用户凭据和全局交互配置，只保留运行 Git 所需的系统变量。"""
    env = {key: value for key, value in os.environ.items() if key.upper() in _GIT_ENV_KEYS}
    env.update({"GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_NOSYSTEM": "1", "LC_ALL": "C"})
    return env


def run_git(repository: Path, arguments: list[str], *, input_bytes: bytes | None = None) -> subprocess.CompletedProcess[bytes]:
    """在指定仓库运行受控 Git 命令并返回原始字节结果。"""
    try:
        return subprocess.run(
            ["git", "-C", str(repository), *arguments],
            input=input_bytes,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=_git_env(),
            # 避免 Windows 开发服务所在控制台的中断信号传给短生命周期 Git 进程。
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            shell=False,
            check=False,
        )
    except OSError as exc:
        raise RunnerError("GIT_UNAVAILABLE", "无法启动 Git") from exc


@dataclass
class CleanupReport:
    """泄漏位置仅保存在服务端内部目录记录中，不进入公开响应。"""

    cleaned: bool
    residual_path: Path | None = None
    reason: str = ""


@dataclass(frozen=True)
class OrphanCleanupResult:
    """启动恢复时对库外工作树归属记录的清理汇总。"""

    cleaned: int
    failures: tuple[CleanupReport, ...]


class IsolatedWorktree:
    """一次验证或测试独占的临时工作树，支持上下文管理自动清理。"""

    def __init__(self, repository: Path, root: Path, revision: str, *, prefix: str) -> None:
        self.repository = repository.resolve()  # 已登记的源仓库，不写入其工作区或索引
        self.root = root.resolve()  # 仅允许在此根目录下创建
        self.revision = revision  # 完整提交号
        self.token = f"{prefix}-{uuid.uuid4().hex[:16]}"  # 目录归属标识
        self.path = self.root / self.token
        self.lease_path = self.root.parent / "leases" / f"{self.token}.json"
        self.created = False  # 是否已成功登记为 Git worktree
        self.cleanup_report: CleanupReport | None = None

    def __enter__(self) -> "IsolatedWorktree":
        self.create()
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        self.cleanup()

    def create(self) -> None:
        """核对提交后创建分离工作树；不触碰原仓库的 HEAD、索引或工作区。"""
        if not self.repository.is_dir():
            raise RunnerError("REPOSITORY_UNAVAILABLE", "已登记的仓库目录不可用")
        verified = run_git(self.repository, ["rev-parse", "--verify", f"{self.revision}^{{commit}}"])
        resolved = verified.stdout.decode("utf-8", "replace").strip().lower()
        if verified.returncode != 0 or resolved != self.revision.lower():
            raise RunnerError("REVISION_UNAVAILABLE", "固定提交在目标仓库中不可读取")
        try:
            self.root.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise RunnerError("WORKTREE_CREATE_FAILED", "无法准备隔离工作树根目录") from exc
        if self.path.exists():
            raise RunnerError("WORKTREE_CREATE_FAILED", "隔离工作树目录标识冲突")
        added = run_git(
            self.repository,
            ["worktree", "add", "--detach", str(self.path), self.revision],
        )
        if added.returncode != 0 or not self.path.is_dir():
            detail = added.stderr.decode("utf-8", "replace")[-500:]
            raise RunnerError("WORKTREE_CREATE_FAILED", "无法从固定提交创建工作树", detail=detail)
        self.created = True
        try:
            self.lease_path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.lease_path.with_name(f".{self.lease_path.name}.tmp")
            temporary.write_text(json.dumps({
                "token": self.token,
                "path": str(self.path.resolve()),
                "root": str(self.root),
                "repository": str(self.repository),
                "revision": self.revision,
                "created_epoch": time.time(),
            }, ensure_ascii=False), encoding="utf-8")
            os.replace(temporary, self.lease_path)
        except OSError as exc:
            self.cleanup()
            raise RunnerError("WORKTREE_LEASE_FAILED", "无法登记隔离工作树归属") from exc

    def cleanup(self) -> CleanupReport:
        """只释放本对象登记的目录，重复调用保持幂等并保留首次失败原因。"""
        if self.cleanup_report is not None:
            return self.cleanup_report
        if not self.created:
            self.cleanup_report = CleanupReport(cleaned=True)
            return self.cleanup_report

        # 路径必须仍指向本对象在受控根目录下按随机标识创建的位置。
        try:
            resolved_path = self.path.resolve()
            inside_root = resolved_path.parent == self.root
        except OSError:
            inside_root = False
        if not inside_root or resolved_path.name != self.token:
            self.cleanup_report = CleanupReport(False, self.path, "OWNERSHIP_UNVERIFIED")
            return self.cleanup_report

        removed = run_git(self.repository, ["worktree", "remove", "--force", str(self.path)])
        if removed.returncode == 0 and not self.path.exists():
            try:
                self.lease_path.unlink(missing_ok=True)
            except OSError:
                self.cleanup_report = CleanupReport(False, None, "LEASE_REMOVE_FAILED")
            else:
                self.cleanup_report = CleanupReport(cleaned=True)
        else:
            detail = removed.stderr.decode("utf-8", "replace")
            reason = "DIRECTORY_REMAINS" if self.path.exists() else "GIT_WORKTREE_REMOVE_FAILED"
            self.cleanup_report = CleanupReport(False, self.path if self.path.exists() else None, reason)
        return self.cleanup_report


def cleanup_orphan_worktrees(worktree_root: Path, authorized_roots: Iterable[Path]) -> OrphanCleanupResult:
    """启动时仅释放有归属记录、位于受控根且源仓库仍在白名单内的遗留工作树。

    归属记录在创建成功后才写入；移除成功后立即删除记录，因此正常工作的其它
    进程不会留下孤立的已注册路径。若记录缺失或路径校验失败，宁可保留待人工
    核查，也不按名称猜测删除。
    """
    root = worktree_root.resolve()
    lease_directory = root.parent / "leases"
    if not lease_directory.is_dir():
        return OrphanCleanupResult(0, ())
    roots = tuple(path.expanduser().resolve() for path in authorized_roots)
    cleaned = 0
    failures: list[CleanupReport] = []
    for lease in sorted(lease_directory.glob("*.json")):
        try:
            payload = json.loads(lease.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            failures.append(CleanupReport(False, None, "LEASE_UNREADABLE"))
            continue
        if not isinstance(payload, dict):
            failures.append(CleanupReport(False, None, "LEASE_INVALID"))
            continue
        token, raw_path, raw_repository = payload.get("token"), payload.get("path"), payload.get("repository")
        if (
            not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,96}", token)
            or lease.stem != token or not isinstance(raw_path, str) or not isinstance(raw_repository, str)
        ):
            failures.append(CleanupReport(False, None, "LEASE_INVALID"))
            continue
        try:
            target = (root / token).resolve()
            repository = Path(raw_repository).expanduser().resolve()
            recorded_path = Path(raw_path).resolve()
            authorized = any(repository.is_relative_to(base) for base in roots)
        except OSError:
            failures.append(CleanupReport(False, None, "LEASE_PATH_UNRESOLVED"))
            continue
        if (
            target.parent != root or recorded_path != target or not authorized
            or not repository.is_dir() or target.is_symlink()
        ):
            failures.append(CleanupReport(False, target if target.exists() else None, "LEASE_OWNERSHIP_UNVERIFIED"))
            continue
        if not target.exists():
            # 文件目录已经不存在，清理本执行器自己的归属记录即可。
            try:
                lease.unlink(missing_ok=True)
            except OSError:
                failures.append(CleanupReport(False, None, "LEASE_REMOVE_FAILED"))
            else:
                cleaned += 1
            continue
        removed = run_git(repository, ["worktree", "remove", "--force", str(target)])
        if removed.returncode == 0 and not target.exists():
            try:
                lease.unlink(missing_ok=True)
            except OSError:
                failures.append(CleanupReport(False, None, "LEASE_REMOVE_FAILED"))
            else:
                cleaned += 1
        else:
            failures.append(CleanupReport(False, target if target.exists() else None, "ORPHAN_REMAINS"))
    return OrphanCleanupResult(cleaned, tuple(failures))
