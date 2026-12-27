"""基线采集、受限 pytest 子进程和完整节点结果解析。

服务端只按配置别名装配解释器与参数数组。探针 JSON 是逐节点结果来源，
JUnit XML 作为独立可复核报告；两者缺失或损坏都不能判为测试通过。
"""

from __future__ import annotations

import json
import os
import re
import signal
import sqlite3
import subprocess
import time
import threading
import uuid
import xml.etree.ElementTree as ET
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from app.config import Settings
from app.runner.contracts import Baseline, BaselineNode, NodeOutcome, Snapshot
from app.runner.automatic import prepare_profile
from app.runner.diagnostics import explain
from app.runner.repository import save_outcome_flags
from app.runner.errors import RunnerError
from app.runner.repository import replace_run_result, write_artifact
from app.runner.runtime import RunnerProfile, RunnerRuntime
from app.runner.worktree import IsolatedWorktree
from app.storage import connect

_ESSENTIAL_ENV = {
    "PATH", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT",
    "NUMBER_OF_PROCESSORS", "LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH",
}
_REASONS: dict[NodeOutcome, str] = {
    "passed": "",
    "failed": "断言失败",
    "error": "执行错误",
    "skipped": "跳过",
    "missing": "未运行",
}


@dataclass(frozen=True)
class ExecutionOutcome:
    """一次 pytest 进程的终态、已确认节点、退出码与耗时。"""

    status: str
    nodes: tuple[BaselineNode, ...]
    exit_code: int | None
    elapsed_ms: int
    flags: tuple[str, ...]


def _sanitize(text: str, paths: tuple[Path, ...]) -> str:
    """日志写盘前替换本机绝对路径和常见凭据形态，不保留样例令牌明文。"""
    cleaned = text
    for path in sorted((str(item) for item in paths if str(item)), key=len, reverse=True):
        cleaned = cleaned.replace(path, "<isolated>")
        cleaned = cleaned.replace(path.replace("\\", "/"), "<isolated>")
        cleaned = cleaned.replace(path.replace("/", "\\"), "<isolated>")
    cleaned = re.sub(r"""(?i)(['"]?[\w.-]*(?:password|passwd|secret|api[_-]?key|token)['"]?\s*[:=]\s*)['"][^'"\r\n]+['"]""",
                     r'\1"<redacted>"', cleaned)
    cleaned = re.sub(r"\bgh[pousr]_[A-Za-z0-9]{16,}\b", "<redacted-token>", cleaned)
    cleaned = re.sub(r"\bgithub_pat_[A-Za-z0-9_]{16,}\b", "<redacted-token>", cleaned)
    cleaned = re.sub(r"\bsk-[A-Za-z0-9_-]{16,}\b", "<redacted-token>", cleaned)
    cleaned = re.sub(r"\bAKIA[0-9A-Z]{16}\b", "<redacted-token>", cleaned)
    cleaned = re.sub(r"(?im)^([ \t]*authorization[ \t]*:[ \t]*).*$", r"\1<redacted>", cleaned)
    cleaned = re.sub(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{8,}", "Bearer <redacted>", cleaned)
    cleaned = re.sub(
        r"(?i)\b(token|secret|password|passwd|api[_-]?key)\b(\s*[:=]\s*)([^\s,;]+)",
        r"\1\2<redacted>", cleaned,
    )
    return cleaned.replace(str(Path.home()), "<home>").replace(Path.home().as_posix(), "<home>")


def _write_log(runtime: RunnerRuntime, run_id: str, stdout: bytes, stderr: bytes,
               worktree: Path, repository: Path) -> None:
    """合并 stdout/stderr 为脱敏日志制品，保存失败不影响原始测试终态。"""
    raw = stdout.decode("utf-8", "replace")
    if stderr:
        raw += ("\n" if raw and not raw.endswith("\n") else "") + stderr.decode("utf-8", "replace")
    cleaned = _sanitize(raw, (runtime.data_dir, worktree, repository))
    try:
        write_artifact(runtime, f"runs/{run_id}/pytest.log", cleaned.encode("utf-8"))
    except RunnerError:
        pass


def _write_cleanup(runtime: RunnerRuntime, run_id: str, cleaned: bool, reason: str,
                   residual: Path | None, scope: str) -> None:
    """清理失败仅在本机内部记录归属和执行编号，不向接口暴露绝对目录。"""
    payload = {
        "run_id": run_id,
        "scope": scope,
        "cleaned": cleaned,
        "reason": reason,
        "residual": str(residual) if residual is not None else None,
    }
    path = runtime.data_dir / "cleanup" / f"{run_id}.json"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


def _terminate_tree(process: subprocess.Popen[bytes]) -> None:
    """超时只终止本次创建的子进程及其后代，保留父进程和已有探针数据。"""
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, shell=False, check=False, timeout=10,
            )
        except (OSError, subprocess.SubprocessError):
            pass
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except OSError:
            pass
    if process.poll() is None:
        try:
            process.kill()
        except OSError:
            pass


def _classify_node(phases: dict[str, dict[str, object]]) -> tuple[NodeOutcome, int] | None:
    """把三阶段报告折算为一个节点结论；未完整结束的阶段返回 None。"""
    setup = phases.get("setup")
    call = phases.get("call")
    teardown = phases.get("teardown")
    if not isinstance(setup, dict):
        return None
    duration = sum(max(0.0, float(item.get("duration") or 0.0)) for item in phases.values() if isinstance(item, dict))
    milliseconds = max(0, int(round(duration * 1000)))
    setup_outcome = setup.get("outcome")
    if setup_outcome == "failed":
        return "error", milliseconds
    if setup_outcome == "skipped":
        if isinstance(teardown, dict) and teardown.get("outcome") == "failed":
            return "error", milliseconds
        return "skipped", milliseconds
    if setup_outcome != "passed" or not isinstance(call, dict):
        return None
    call_outcome = call.get("outcome")
    teardown_failed = isinstance(teardown, dict) and teardown.get("outcome") == "failed"
    if not isinstance(teardown, dict):
        return None
    if call_outcome == "failed":
        return ("error" if teardown_failed else "failed"), milliseconds
    if call_outcome == "skipped":
        return ("error" if teardown_failed else "skipped"), milliseconds
    if call_outcome == "passed":
        return ("error" if teardown_failed or teardown.get("outcome") != "passed" else "passed"), milliseconds
    return "error", milliseconds


def _read_probe(path: Path) -> dict[str, object] | None:
    """读取原子探针 JSON；缺失或损坏返回 None，由调用方判为不可信。"""
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def _valid_junit(path: Path) -> bool:
    """JUnit 必须是可解析 XML 且至少包含一个 testcase，空壳报告不算证据。"""
    try:
        root = ET.fromstring(path.read_bytes())
    except (OSError, ET.ParseError):
        return False
    return root.tag in {"testsuite", "testsuites"} and root.find(".//testcase") is not None


def _sanitize_junit(path: Path, paths: tuple[Path, ...]) -> None:
    """对可解析 JUnit 的文本和属性脱敏后原子回写，保持 XML 结构与转义合法。"""
    try:
        tree = ET.parse(path)
    except (OSError, ET.ParseError):
        return
    for element in tree.getroot().iter():
        # 本机主机名与仓库证据无关，不随 JUnit 导出。
        element.attrib.pop("hostname", None)
        if element.text:
            element.text = _sanitize(element.text, paths)
        if element.tail:
            element.tail = _sanitize(element.tail, paths)
        for key, value in list(element.attrib.items()):
            element.attrib[key] = _sanitize(value, paths)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        tree.write(temporary, encoding="utf-8", xml_declaration=True)
        os.replace(temporary, path)
    except OSError:
        try:
            temporary.unlink()
        except OSError:
            pass


def _pytest_config(worktree: Path, sandbox: Path) -> Path:
    """优先使用目标仓库根目录的真实配置，否则用沙箱空配置阻断向平台目录上溯。

    worktree 默认位于平台 backend/var 下，若让 pytest 自动寻找配置会读到平台
    自己的 pytest.ini，使 node_id 带平台相对路径。显式 -c 与 --rootdir 可以
    隔离这种宿主配置泄漏，同时保留被测仓库原生测试配置。
    """
    markers = {
        "pytest.ini": "[pytest]",
        "pyproject.toml": "[tool.pytest.ini_options]",
        "tox.ini": "[pytest]",
        "setup.cfg": "[tool:pytest]",
    }
    root = worktree.resolve()
    for name, marker in markers.items():
        candidate = worktree / name
        try:
            resolved = candidate.resolve(strict=True)
        except OSError:
            continue
        if candidate.is_symlink() or not resolved.is_relative_to(root) or not resolved.is_file():
            continue
        try:
            text = resolved.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if name == "pytest.ini" or marker in text:
            return resolved
    # 放在 worktree 外，避免把平台探针配置写入受测源码目录或污染 Git 状态。
    empty = sandbox / "pytest-platform.ini"
    empty.write_text("[pytest]\n", encoding="utf-8")
    return empty


def _nodes_from_probe(probe: dict[str, object] | None) -> tuple[list[BaselineNode], list[str], bool, bool]:
    """返回已完整结束节点、收集错误、探针是否结束以及是否全部节点有结论。"""
    if probe is None:
        return [], [], False, False
    collected_raw = probe.get("collected")
    phases_raw = probe.get("phases")
    errors_raw = probe.get("collection_errors")
    if not isinstance(collected_raw, list) or not isinstance(phases_raw, dict) or not isinstance(errors_raw, list):
        return [], [], False, False
    collected: list[str] = []
    for item in collected_raw:
        if isinstance(item, str) and item and item not in collected:
            collected.append(item)
    nodes: list[BaselineNode] = []
    all_conclusive = True
    for node_id in collected:
        phases = phases_raw.get(node_id)
        classified = _classify_node(phases) if isinstance(phases, dict) else None
        if classified is None:
            all_conclusive = False
            continue
        outcome, duration = classified
        nodes.append(BaselineNode(node_id=node_id, outcome=outcome, duration_ms=duration, reason=_REASONS[outcome]))
    errors = [str(item.get("nodeid") or "collection") for item in errors_raw if isinstance(item, dict)]
    return nodes, errors, bool(probe.get("complete")), all_conclusive


def run_pytest(
    worktree: Path,
    profile: RunnerProfile,
    runtime: RunnerRuntime,
    run_id: str,
    repository: Path,
    *,
    cancel_event: threading.Event | None = None,
) -> ExecutionOutcome:
    """在指定隔离工作树运行一次 pytest，解析终态并保存脱敏日志和 JUnit。"""
    run_dir = runtime.artifact_root / "runs" / run_id
    sandbox = runtime.data_dir / "sandbox" / run_id
    temporary, home = sandbox / "tmp", sandbox / "home"
    try:
        run_dir.mkdir(parents=True, exist_ok=True)
        temporary.mkdir(parents=True, exist_ok=True)
        home.mkdir(parents=True, exist_ok=True)
    except OSError:
        return ExecutionOutcome("failed", (), None, 0, ("SANDBOX_CREATE_FAILED",))
    probe_path = run_dir / "probe.json"
    junit_path = run_dir / "junit.xml"
    for stale in (probe_path, junit_path):
        try:
            stale.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            return ExecutionOutcome("failed", (), None, 0, ("ARTIFACT_PREPARE_FAILED",))

    interpreter = profile.resolved_python()
    if not interpreter.is_file():
        _write_log(runtime, run_id, b"", b"configured interpreter unavailable\n", worktree, repository)
        return ExecutionOutcome("failed", (), None, 0, ("PYTHON_UNAVAILABLE",))
    probe_directory = Path(__file__).resolve().parent
    env: dict[str, str] = {}
    for key, value in os.environ.items():
        if key.upper() in _ESSENTIAL_ENV:
            env[key.upper()] = value
    env.update({
        "TEMP": str(temporary), "TMP": str(temporary), "TMPDIR": str(temporary),
        "HOME": str(home), "USERPROFILE": str(home),
        "PYTHONPATH": str(probe_directory),
        "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONNOUSERSITE": "1",
        "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
        "PLATFORM_RUNNER_PROBE": str(probe_path),
        "LC_ALL": "C.UTF-8", "LANG": "C.UTF-8",
    })
    try:
        config_path = _pytest_config(worktree, sandbox)
        # 即使项目已有 pytest 配置，也要优先加载当前隔离副本中的 src 包。
        source = worktree / "src"
        if source.is_dir() and source.resolve().is_relative_to(worktree.resolve()):
            env["PYTHONPATH"] += os.pathsep + str(source.resolve())
    except OSError:
        return ExecutionOutcome("failed", (), None, 0, ("PYTEST_CONFIG_PREPARE_FAILED",))
    # 先固定受测仓库为 rootdir，再挂探针并追加服务端登记的参数数组。
    command = [
        str(interpreter), "-m", "pytest", "-c", str(config_path), "--rootdir", str(worktree),
        "-p", "_platform_runner_probe", f"--junitxml={junit_path}", *profile.pytest_args,
    ]
    creationflags = 0
    popen_extra: dict[str, object] = {}
    if os.name == "nt":
        creationflags = subprocess.CREATE_NEW_PROCESS_GROUP | getattr(subprocess, "CREATE_NO_WINDOW", 0)
    else:
        popen_extra["start_new_session"] = True
    started = time.perf_counter()
    timed_out = False
    try:
        process = subprocess.Popen(
            command, cwd=worktree, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, shell=False, creationflags=creationflags, **popen_extra,
        )
    except OSError:
        _write_log(runtime, run_id, b"", b"test process could not start\n", worktree, repository)
        return ExecutionOutcome("failed", (), None, 0, ("PROCESS_START_FAILED",))
    cancelled = False
    stdout, stderr = b"", b""
    deadline = time.monotonic() + profile.timeout_seconds
    while True:
        if cancel_event is not None and cancel_event.is_set():
            cancelled = True
            break
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            timed_out = True
            break
        try:
            # 短间隔轮询使取消请求无需等待 180 秒上限；超时累计仍使用单调时钟。
            stdout, stderr = process.communicate(timeout=min(0.1, remaining))
            break
        except subprocess.TimeoutExpired:
            continue
    if cancelled or timed_out:
        _terminate_tree(process)
        try:
            stdout, stderr = process.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            stdout, stderr = b"", b"test process did not terminate after timeout\n"
    elapsed_ms = max(0, int(round((time.perf_counter() - started) * 1000)))
    exit_code = process.poll()
    _write_log(runtime, run_id, stdout, stderr, worktree, repository)
    probe = _read_probe(probe_path)
    nodes, collection_errors, complete, all_conclusive = _nodes_from_probe(probe)
    flags: list[str] = []
    if cancelled:
        status = "interrupted"
        flags.append("RUN_CANCELLED")
    elif timed_out:
        status = "timed_out"
        flags.append("RUN_TIMED_OUT")
    else:
        status = "finished"
        if probe is None:
            status = "failed"
            flags.append("PROBE_MISSING")
        elif not complete:
            status = "failed"
            flags.append("PROBE_INCOMPLETE")
        elif collection_errors:
            status = "failed"
            flags.append("COLLECTION_ERROR")
        elif not nodes:
            status = "failed"
            flags.append("NO_TESTS")
        elif not all_conclusive:
            status = "failed"
            flags.append("NODE_RESULT_INCOMPLETE")
        elif not _valid_junit(junit_path):
            status = "failed"
            flags.append("JUNIT_INVALID")
        elif exit_code not in {0, 1}:
            status = "failed"
            flags.append(f"PYTEST_EXIT_{exit_code}")
    if _valid_junit(junit_path):
        # 校验通过或超时留下的有效 XML 都在登记制品前清除本机路径与令牌明文。
        _sanitize_junit(junit_path, (runtime.data_dir, worktree, repository))
    return ExecutionOutcome(status=status, nodes=tuple(nodes), exit_code=exit_code, elapsed_ms=elapsed_ms, flags=tuple(flags))


def _repository_for_snapshot(db: sqlite3.Connection, runtime: RunnerRuntime, snapshot: Snapshot, profile: str) -> Path:
    """由数据库登记与受信根目录解析固定仓库，拒绝接口传入任意路径。"""
    row = db.execute(
        """
        SELECT r.root_key, r.relative_path, r.revision, i.scope_id, i.profile, i.status
        FROM repositories AS r JOIN indexes_registry AS i ON i.repo_id=r.repo_id
        WHERE r.repo_id=? AND i.index_id=?
        """,
        (snapshot.repo_id, snapshot.index_id),
    ).fetchone()
    if row is None or row["revision"] != snapshot.revision or row["scope_id"] != snapshot.scope_id:
        raise RunnerError("BASELINE_BINDING_FAILED", "快照与登记的仓库、索引或范围不一致")
    if row["profile"] != profile or row["status"] not in {"ready", "building"}:
        raise RunnerError("BASELINE_PROFILE_MISMATCH", "测试配置与已登记索引不匹配或尚未就绪")
    if profile not in runtime.config.profiles:
        raise RunnerError("RUNNER_CONFIG_MISSING", "执行器尚未登记该测试配置")
    root_value = runtime.config.roots.get(row["root_key"])
    if root_value is None:
        raise RunnerError("RUNNER_CONFIG_MISSING", "执行器尚未登记该仓库的授权根目录")
    root = root_value.expanduser().resolve()
    raw_relative = str(row["relative_path"]).replace("\\", "/")
    if raw_relative in {"", "."}:
        repository = root
    else:
        pure = PurePosixPath(raw_relative)
        if pure.is_absolute() or any(part in {"", ".", ".."} for part in pure.parts):
            raise RunnerError("BASELINE_BINDING_FAILED", "登记的仓库相对路径不安全")
        repository = (root.joinpath(*pure.parts)).resolve()
    if not repository.is_relative_to(root) or not repository.is_dir():
        raise RunnerError("REPOSITORY_UNAVAILABLE", "授权根目录下的目标仓库不存在")
    return repository


def prepare_baseline(
    snapshot: Snapshot,
    profile: str,
    *,
    runtime: RunnerRuntime | None = None,
    db: sqlite3.Connection | None = None,
) -> Baseline:
    """在干净 detached worktree 采集并持久化基线，完整节点名作为后续唯一分母。"""
    active_runtime = runtime or RunnerRuntime.from_settings(Settings())
    owns_db = db is None
    connection = db if db is not None else connect(active_runtime.db_path)
    run_id = "run_" + uuid.uuid4().hex
    worktree: IsolatedWorktree | None = None
    try:
        try:
            repository = _repository_for_snapshot(connection, active_runtime, snapshot, profile)
        except sqlite3.DatabaseError as exc:
            raise RunnerError("BASELINE_DATABASE_FAILED", "平台数据库尚不可用于采集基线") from exc
        profile_config = active_runtime.config.profiles[profile]
        try:
            with connection:
                connection.execute(
                    """
                    INSERT INTO runs(run_id,index_id,attempt_id,baseline_id,profile,status,elapsed_ms,exit_code)
                    VALUES (?,?,NULL,NULL,?, 'running',NULL,NULL)
                    """,
                    (run_id, snapshot.index_id, profile),
                )
        except sqlite3.DatabaseError as exc:
            raise RunnerError("BASELINE_REGISTER_FAILED", "无法登记基线运行") from exc

        try:
            worktree = IsolatedWorktree(repository, active_runtime.worktree_root, snapshot.revision, prefix="baseline")
            worktree.create()
            profile_config = prepare_profile(connection, snapshot, repository, worktree.path, profile, profile_config)
            outcome = run_pytest(worktree.path, profile_config, active_runtime, run_id, repository)
            cleanup = worktree.cleanup()
            if not cleanup.cleaned:
                _write_cleanup(active_runtime, run_id, False, cleanup.reason, cleanup.residual_path, "baseline")
            persisted = replace_run_result(
                connection, run_id, status=outcome.status, elapsed_ms=outcome.elapsed_ms,
                exit_code=outcome.exit_code, nodes=list(outcome.nodes),
            )
            if not persisted:
                raise RunnerError("BASELINE_STATE_CHANGED", "基线运行状态已被其他进程修改")
        except RunnerError as exc:
            connection.execute(
                "UPDATE runs SET status='failed',exit_code=NULL WHERE run_id=? AND status='running'", (run_id,),
            )
            connection.commit()
            raise RunnerError("BASELINE_FAILED", f"修复前测试未启动。{exc.message}", detail=exc.code) from exc
        except Exception as exc:
            connection.execute(
                "UPDATE runs SET status='failed',exit_code=NULL WHERE run_id=? AND status='running'", (run_id,),
            )
            connection.commit()
            raise RunnerError("BASELINE_FAILED", "修复前测试异常中断，请核对测试环境、磁盘空间和临时目录权限。") from exc
        finally:
            if worktree is not None and worktree.cleanup_report is None:
                report = worktree.cleanup()
                if not report.cleaned:
                    _write_cleanup(active_runtime, run_id, False, report.reason, report.residual_path, "baseline")

        if outcome.status != "finished":
            codes = ",".join(outcome.flags) or outcome.status
            save_outcome_flags(active_runtime, run_id, outcome.status, outcome.flags)
            message = explain(active_runtime, run_id, outcome.status, outcome.exit_code, outcome.flags)
            raise RunnerError("BASELINE_FAILED", message, detail=codes)
        return Baseline(
            baseline_id=run_id, index_id=snapshot.index_id, profile=profile, nodes=outcome.nodes,
        )
    finally:
        if owns_db:
            connection.close()
