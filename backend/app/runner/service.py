"""验证后端用例服务：API-07/08 的持久化、去重、后台执行与结果对照。"""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from contextlib import closing
from dataclasses import dataclass
from hashlib import sha256

from app.api.common import ApiError
from app.config import Settings
from app.domain.evaluation import RunDetail, RunReceipt
from app.runner.comparison import compare_nodes
from app.runner.contracts import BaselineNode, PatchCheck, Snapshot, TargetSymbol
from app.runner.automatic import prepare_profile
from app.runner.errors import RunnerError
from app.runner.diagnostics import explain
from app.runner.pytest_runner import (
    ExecutionOutcome,
    _repository_for_snapshot,
    _valid_junit,
    _write_cleanup,
    run_pytest,
)
from app.runner.repository import (
    artifact_path,
    content_sha256,
    load_outcome_flags,
    replace_run_result,
    recover_interrupted,
    save_outcome_flags,
    utc_now,
)
from app.runner.runtime import RunnerRuntime
from app.runner.validation import validate_patch
from app.runner.worktree import IsolatedWorktree, cleanup_orphan_worktrees, run_git
from app.storage import connect


@dataclass(frozen=True)
class _VerifiedPatch:
    """入队前重新核对过的不可变补丁与基线信息。"""

    snapshot: Snapshot
    target: TargetSymbol
    baseline_id: str
    baseline_nodes: tuple[BaselineNode, ...]
    raw_diff: bytes


def _payload_hash(attempt_id: str, patch_id: str, profile: str) -> str:
    """同一轮次的幂等载荷只包含请求体字段与路径资源。"""
    payload = {"attempt_id": attempt_id, "patch_id": patch_id, "profile": profile}
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256(canonical.encode("utf-8")).hexdigest()


def _baseline_nodes(db: sqlite3.Connection, baseline_id: str) -> tuple[BaselineNode, ...]:
    """按插入顺序读取冻结基线节点，完整 node_id 不做短名归一。"""
    rows = db.execute(
        "SELECT node_id,outcome,duration_ms,reason FROM test_nodes WHERE run_id=? ORDER BY rowid",
        (baseline_id,),
    ).fetchall()
    return tuple(BaselineNode(
        node_id=row["node_id"], outcome=row["outcome"], duration_ms=row["duration_ms"], reason=row["reason"] or "",
    ) for row in rows)


def _blocked(message: str = "补丁尚未通过校验，或与当前轮次、快照及测试配置不匹配") -> ApiError:
    """所有补丁可信度失败统一映射到约定的 409 PATCH_BLOCKED。"""
    return ApiError(409, "PATCH_BLOCKED", message)


def _verify_patch_for_attempt(
    db: sqlite3.Connection, runtime: RunnerRuntime, attempt_id: str, patch_id: str, profile: str,
) -> _VerifiedPatch:
    """核对数据库绑定、制品摘要及重新执行静态校验，缺一项都不允许入队。"""
    row = db.execute(
        """
        SELECT a.attempt_id,a.task_id,a.patch_id,a.status AS attempt_status,a.checks,a.symbol_id,
               t.index_id,t.baseline_id,t.status AS task_status,
               i.repo_id,i.scope_id,i.profile AS index_profile,i.allowed_paths,i.status AS index_status,
               r.revision,s.path AS symbol_path,s.qualified_name,s.line_start,s.line_end
        FROM attempts AS a
        JOIN tasks AS t ON t.task_id=a.task_id
        JOIN indexes_registry AS i ON i.index_id=t.index_id
        JOIN repositories AS r ON r.repo_id=i.repo_id
        JOIN symbols AS s ON s.symbol_id=a.symbol_id
        WHERE a.attempt_id=?
        """,
        (attempt_id,),
    ).fetchone()
    if row is None:
        raise ApiError(404, "ATTEMPT_UNKNOWN", "找不到对应修复轮次")
    if row["patch_id"] != patch_id or row["attempt_status"] in {"generating", "rejected"}:
        raise _blocked()
    if row["task_status"] in {"cancelled", "cancelling", "published"}:
        raise _blocked("任务已取消、正在取消或已经发布，不能启动新的验证运行")
    if profile != row["index_profile"]:
        raise _blocked("测试配置与冻结索引不匹配")
    if profile not in runtime.config.profiles:
        raise ApiError(503, "RUNNER_UNAVAILABLE", "执行器尚未登记对应的受信测试配置", retryable=False)
    if row["index_status"] != "ready":
        raise _blocked("对应索引尚未就绪")

    try:
        raw_checks = json.loads(row["checks"] or "")
        parsed_checks = [PatchCheck.model_validate(item) for item in raw_checks]
    except (TypeError, ValueError, json.JSONDecodeError):
        raise _blocked("轮次没有可核验的补丁检查记录") from None
    if not parsed_checks or not all(item.passed for item in parsed_checks):
        raise _blocked("补丁静态校验未全部通过，禁止执行测试")

    artifact = db.execute(
        """
        SELECT relative_path,sha256 FROM artifacts
        WHERE artifact_id=? AND attempt_id=? AND kind='diff' AND run_id IS NULL
        """,
        (patch_id, attempt_id),
    ).fetchone()
    if artifact is None:
        raise _blocked("找不到当前轮次绑定的不可变差异制品")
    try:
        raw_diff = artifact_path(runtime, artifact["relative_path"]).read_bytes()
    except (OSError, RunnerError):
        raise _blocked("差异制品缺失或路径不安全") from None
    if content_sha256(raw_diff) != artifact["sha256"]:
        raise _blocked("差异制品摘要与登记值不一致")
    try:
        diff_text = raw_diff.decode("utf-8")
    except UnicodeDecodeError:
        raise _blocked("差异制品不是有效 UTF-8") from None

    baseline_id = row["baseline_id"]
    if not baseline_id:
        raise _blocked("任务尚未冻结测试基线")
    baseline_run = db.execute(
        """
        SELECT run_id FROM runs
        WHERE run_id=? AND attempt_id IS NULL AND baseline_id IS NULL
          AND index_id=? AND profile=? AND status='finished'
        """,
        (baseline_id, row["index_id"], profile),
    ).fetchone()
    baseline_nodes = _baseline_nodes(db, baseline_id) if baseline_run is not None else ()
    if baseline_run is None or not baseline_nodes:
        raise _blocked("冻结基线不存在、尚未完成或与当前配置不匹配")

    try:
        snapshot = Snapshot(
            repo_id=row["repo_id"], revision=row["revision"], index_id=row["index_id"], scope_id=row["scope_id"],
        )
        target = TargetSymbol(
            symbol_id=row["symbol_id"], path=row["symbol_path"], qualified_name=row["qualified_name"],
            line_start=row["line_start"], line_end=row["line_end"],
        )
        allowed_paths = json.loads(row["allowed_paths"])
    except (ValueError, TypeError, json.JSONDecodeError):
        raise _blocked("轮次、快照或目标符号登记信息不完整") from None
    if not isinstance(allowed_paths, list) or not all(isinstance(item, str) for item in allowed_paths):
        raise _blocked("授权路径清单格式错误")

    result = validate_patch(
        snapshot, allowed_paths, target, diff_text, runtime=runtime, db=db, patch_id=patch_id,
    )
    if not result.passed:
        reason = next((check.message for check in result.checks if not check.passed), "无法验证补丁")
        raise _blocked(f"测试尚未启动。重新检查补丁时发现问题：{reason}")
    if result.sha256 != artifact["sha256"]:
        raise _blocked("复核时补丁内容发生变化，测试未启动")
    return _VerifiedPatch(snapshot, target, baseline_id, baseline_nodes, raw_diff)


def _receipt_for_existing(db: sqlite3.Connection, run_id: str) -> RunReceipt:
    """同一请求键返回首次受理的运行编号和其当前真实状态。"""
    row = db.execute("SELECT run_id,status FROM runs WHERE run_id=?", (run_id,)).fetchone()
    if row is None or row["status"] not in {"queued", "running", "finished", "failed", "timed_out", "interrupted"}:
        raise ApiError(503, "RUN_STATE_INVALID", "已登记的运行状态不可读取", retryable=False)
    return RunReceipt(run_id=row["run_id"], status=row["status"])


def start_run(
    attempt_id: str,
    patch_id: str,
    profile: str,
    idempotency_key: str,
    *,
    db: sqlite3.Connection | None = None,
    runtime: RunnerRuntime | None = None,
    actor: str = "local",
) -> RunReceipt:
    """验证补丁后在短事务中登记请求键和运行，提交后才交给后台单线程执行。"""
    active_runtime = runtime or RunnerRuntime.from_settings(Settings())
    owns_db = db is None
    connection = db if db is not None else connect(active_runtime.db_path)
    action = f"api_07:start_run:{attempt_id}"
    request_hash = _payload_hash(attempt_id, patch_id, profile)
    try:
        existing = connection.execute(
            "SELECT payload_hash,result_ref FROM request_keys WHERE actor=? AND action=? AND request_key=?",
            (actor, action, idempotency_key),
        ).fetchone()
        if existing is not None:
            if existing["payload_hash"] != request_hash:
                raise ApiError(409, "KEY_REUSED", "同一请求键不能用于不同的请求内容")
            return _receipt_for_existing(connection, existing["result_ref"])

        verified = _verify_patch_for_attempt(connection, active_runtime, attempt_id, patch_id, profile)
        run_id = "run_" + uuid.uuid4().hex
        newly_created = False
        try:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                "SELECT payload_hash,result_ref FROM request_keys WHERE actor=? AND action=? AND request_key=?",
                (actor, action, idempotency_key),
            ).fetchone()
            if existing is not None:
                if existing["payload_hash"] != request_hash:
                    connection.rollback()
                    raise ApiError(409, "KEY_REUSED", "同一请求键不能用于不同的请求内容")
                connection.rollback()
                return _receipt_for_existing(connection, existing["result_ref"])

            # 其它请求可能已在本次校验期间创建了同一轮次的活动运行。
            active = connection.execute(
                "SELECT run_id,status FROM runs WHERE attempt_id=? AND status IN ('queued','running') ORDER BY rowid DESC LIMIT 1",
                (attempt_id,),
            ).fetchone()
            current = connection.execute(
                "SELECT patch_id,status FROM attempts WHERE attempt_id=?", (attempt_id,),
            ).fetchone()
            if current is None or current["patch_id"] != patch_id or current["status"] in {"generating", "rejected"}:
                connection.rollback()
                raise _blocked()
            latest = connection.execute("""
                SELECT a.attempt_id,t.status FROM attempts a JOIN tasks t USING(task_id)
                WHERE a.task_id=(SELECT task_id FROM attempts WHERE attempt_id=?) ORDER BY seq DESC LIMIT 1
            """, (attempt_id,)).fetchone()
            if latest[0] != attempt_id or latest[1] in {"cancelled","cancelling","published","generating"} or connection.execute(
                "SELECT 1 FROM publications WHERE attempt_id=? AND status IN ('pending','unknown')", (attempt_id,)
            ).fetchone():
                raise _blocked("该轮次已失效、取消或正在发布")
            if active is not None:
                run_id, status = active["run_id"], active["status"]
            else:
                status = "queued"
                connection.execute(
                    """
                    INSERT INTO runs(run_id,index_id,attempt_id,baseline_id,profile,status,elapsed_ms,exit_code)
                    VALUES (?,?,?,?,?,'queued',NULL,NULL)
                    """,
                    (run_id, verified.snapshot.index_id, attempt_id, verified.baseline_id, profile),
                )
                connection.execute("""UPDATE tasks SET status='testing',version=version+1,finished_at=NULL
                                      WHERE task_id=(SELECT task_id FROM attempts WHERE attempt_id=?)""", (attempt_id,))
                connection.execute("""INSERT INTO events(task_id,kind,actor,created_at,payload)
                                      SELECT task_id,'run',?,?,? FROM attempts WHERE attempt_id=?""",
                                   (actor, utc_now(), json.dumps(run_id), attempt_id))
                newly_created = True
            connection.execute(
                "INSERT INTO request_keys(actor,action,request_key,payload_hash,result_ref) VALUES (?,?,?,?,?)",
                (actor, action, idempotency_key, request_hash, run_id),
            )
            connection.commit()
        except ApiError:
            if connection.in_transaction:
                connection.rollback()
            raise
        except sqlite3.IntegrityError as exc:
            if connection.in_transaction:
                connection.rollback()
            raise _blocked("运行登记违反冻结基线或活动运行约束") from exc
        except sqlite3.OperationalError as exc:
            if connection.in_transaction:
                connection.rollback()
            raise ApiError(503, "DATABASE_BUSY", "运行登记暂时繁忙，请保留请求键重试", retryable=True) from exc

        if newly_created and not active_runtime.submit(run_id):
            with connection:
                connection.execute(
                    "UPDATE runs SET status='failed',exit_code=NULL WHERE run_id=? AND status='queued'", (run_id,),
                )
                connection.execute("""UPDATE tasks SET status='failed',finished_at=?,version=version+1
                                      WHERE status='testing' AND task_id=(SELECT task_id FROM attempts WHERE attempt_id=?)""",
                                   (utc_now(), attempt_id))
            raise ApiError(503, "RUNNER_UNAVAILABLE", "后台执行器暂不可用，运行未启动", retryable=False)
        return RunReceipt(run_id=run_id, status=status)
    finally:
        if owns_db:
            connection.close()


def get_run(run_id: str, *, db: sqlite3.Connection | None = None, runtime: RunnerRuntime | None = None) -> RunDetail:
    """读取一次已登记运行，以冻结基线为分母补齐终态缺失项并给出阻断原因。"""
    active_runtime = runtime or RunnerRuntime.from_settings(Settings())
    owns_db = db is None
    connection = db if db is not None else connect(active_runtime.db_path)
    try:
        run = connection.execute(
            "SELECT run_id,attempt_id,baseline_id,status,exit_code FROM runs WHERE run_id=?", (run_id,),
        ).fetchone()
        if run is None or run["attempt_id"] is None or run["baseline_id"] is None:
            raise ApiError(404, "RUN_UNKNOWN", "找不到对应测试运行")
        baseline = _baseline_nodes(connection, run["baseline_id"])
        actual = _baseline_nodes(connection, run_id)
        detail = compare_nodes(run["run_id"], run["status"], baseline, actual)
        for flag in load_outcome_flags(active_runtime, run_id):
            if flag not in detail.blockers:
                detail.blockers.append(flag)
        if run["status"] in {"failed", "timed_out", "interrupted"}:
            detail.diagnosis = explain(active_runtime, run_id, run["status"], run["exit_code"])
        return detail
    except sqlite3.DatabaseError as exc:
        raise ApiError(503, "DATABASE_UNAVAILABLE", "运行记录暂时不可读取", retryable=True) from exc
    finally:
        if owns_db:
            connection.close()


def _worker_context(db: sqlite3.Connection, run_id: str) -> sqlite3.Row:
    """读取后台运行所需的最小可信上下文，全部关联均由服务端登记产生。"""
    row = db.execute(
        """
        SELECT r.run_id,r.baseline_id,r.profile,r.index_id,r.attempt_id,
               t.task_id,t.status AS task_status,i.repo_id,i.scope_id,r2.revision,r2.root_key,r2.relative_path
        FROM runs AS r
        JOIN attempts AS a ON a.attempt_id=r.attempt_id
        JOIN tasks AS t ON t.task_id=a.task_id
        JOIN indexes_registry AS i ON i.index_id=r.index_id
        JOIN repositories AS r2 ON r2.repo_id=i.repo_id
        WHERE r.run_id=?
        """,
        (run_id,),
    ).fetchone()
    if row is None:
        raise RunnerError("RUN_UNKNOWN", "运行关联信息不完整")
    return row


def _persist_patch_result(
    db: sqlite3.Connection,
    runtime: RunnerRuntime,
    context: sqlite3.Row,
    outcome: ExecutionOutcome,
    baseline: tuple[BaselineNode, ...],
) -> bool:
    """原子写入节点、终态与轮次结论；任务取消后只留运行证据不推进状态。"""
    detail = compare_nodes(context["run_id"], outcome.status, baseline, outcome.nodes)
    stored = list(outcome.nodes)
    actual_ids = {node.node_id for node in outcome.nodes}
    for item in detail.nodes:
        if item.after == "missing" and item.node_id not in actual_ids:
            stored.append(BaselineNode(
                node_id=item.node_id, outcome="missing", duration_ms=None, reason=item.reason,
            ))
    verdict_attempt = "passed" if outcome.status == "finished" and not detail.blockers else "failed"
    verdict_task = "review" if verdict_attempt == "passed" else "failed"

    def finalize(connection: sqlite3.Connection) -> None:
        """与运行终态同事务更新轮次和任务；取消竞态时保持其状态不变。"""
        state = connection.execute("SELECT status FROM tasks WHERE task_id=?", (context["task_id"],)).fetchone()
        if state is None or state["status"] in {"cancelling", "cancelled", "published"}:
            return
        connection.execute(
            "UPDATE attempts SET status=? WHERE attempt_id=? AND status IN ('validated','testing','passed','failed')",
            (verdict_attempt, context["attempt_id"]),
        )
        connection.execute(
            """
            UPDATE tasks SET status=?,version=version+1,finished_at=?
            WHERE task_id=? AND status NOT IN ('cancelling','cancelled','published')
            """,
            (verdict_task, utc_now(), context["task_id"]),
        )

    save_outcome_flags(runtime, context["run_id"], outcome.status, outcome.flags)
    return replace_run_result(
        db, context["run_id"], status=outcome.status, elapsed_ms=outcome.elapsed_ms,
        exit_code=outcome.exit_code, nodes=stored, after_update=finalize,
    )


def _register_evidence(db: sqlite3.Connection, runtime: RunnerRuntime, context: sqlite3.Row) -> None:
    """为补丁运行登记库外 JUnit 与脱敏日志引用，基线制品由内部目录保留。"""
    for artifact_id, kind, filename in (
        (f"{context['run_id']}_junit", "junit", "junit.xml"),
        (f"{context['run_id']}_log", "log", "pytest.log"),
    ):
        relative = f"runs/{context['run_id']}/{filename}"
        try:
            target = artifact_path(runtime, relative)
            if not target.is_file():
                continue
            if kind == "junit" and not _valid_junit(target):
                continue
            digest = content_sha256(target.read_bytes())
            with db:
                db.execute(
                    """
                    INSERT OR IGNORE INTO artifacts(artifact_id,attempt_id,run_id,kind,relative_path,sha256,created_at)
                    VALUES (?,?,?,?,?,?,?)
                    """,
                    (artifact_id, context["attempt_id"], context["run_id"], kind, relative, digest, utc_now()),
                )
        except (OSError, RunnerError, sqlite3.DatabaseError):
            continue


def execute_run(run_id: str, runtime: RunnerRuntime) -> None:
    """后台任务包装：无论正常、取消或异常，最终都释放本进程的取消登记。"""
    try:
        _execute_run(run_id, runtime)
    finally:
        runtime.release_cancel(run_id)


def _execute_run(run_id: str, runtime: RunnerRuntime) -> None:
    """后台领取 queued 运行，在新工作树应用同一摘要差异并运行冻结配置。"""
    with closing(connect(runtime.db_path)) as db:
        with db:
            claimed = db.execute(
                "UPDATE runs SET status='running' WHERE run_id=? AND status='queued'", (run_id,),
            )
            if claimed.rowcount != 1:
                return
            task_state = db.execute(
                """
                SELECT t.status FROM tasks t JOIN attempts a ON a.task_id=t.task_id
                JOIN runs r ON r.attempt_id=a.attempt_id WHERE r.run_id=?
                """,
                (run_id,),
            ).fetchone()
            # 排队期间任务已进入取消或发布状态时，不再把轮次推进为 testing。
            task_closed_at_claim = task_state is not None and task_state["status"] in {
                "cancelling", "cancelled", "published",
            }
            if task_state is not None and not task_closed_at_claim:
                db.execute(
                    "UPDATE attempts SET status='testing' WHERE attempt_id=(SELECT attempt_id FROM runs WHERE run_id=?) "
                    "AND status IN ('validated','testing','passed','failed')",
                    (run_id,),
                )
        try:
            context = _worker_context(db, run_id)
            baseline = _baseline_nodes(db, context["baseline_id"])
            if context["profile"] not in runtime.config.profiles:
                raise RunnerError("RUNNER_CONFIG_MISSING", "冻结测试配置已不可用")
            snapshot = Snapshot(
                repo_id=context["repo_id"], revision=context["revision"], index_id=context["index_id"], scope_id=context["scope_id"],
            )
            repository = _repository_for_snapshot(db, runtime, snapshot, context["profile"])
            artifact = db.execute(
                """
                SELECT a.relative_path,a.sha256 FROM artifacts a JOIN attempts t ON t.attempt_id=a.attempt_id
                WHERE a.attempt_id=? AND a.artifact_id=t.patch_id AND a.kind='diff' AND a.run_id IS NULL
                """,
                (context["attempt_id"],),
            ).fetchone()
            if artifact is None:
                raise RunnerError("PATCH_ARTIFACT_MISSING", "执行前找不到已核对的补丁制品")
            raw_diff = artifact_path(runtime, artifact["relative_path"]).read_bytes()
            if content_sha256(raw_diff) != artifact["sha256"]:
                raise RunnerError("DIGEST_MISMATCH", "执行前补丁摘要发生变化")

            begun = time.perf_counter()
            cancel_event = runtime.cancel_event(run_id)
            outcome: ExecutionOutcome
            if task_closed_at_claim or (cancel_event is not None and cancel_event.is_set()):
                outcome = ExecutionOutcome("interrupted", (), None, 0, ("RUN_CANCELLED",))
            else:
                worktree = IsolatedWorktree(repository, runtime.worktree_root, snapshot.revision, prefix="run")
                try:
                    worktree.create()
                    name = context["profile"]
                    profile = prepare_profile(db, snapshot, repository, worktree.path, name, runtime.config.profiles[name], baseline)
                    checked = run_git(worktree.path, ["apply", "--check", "--whitespace=nowarn", "-"], input_bytes=raw_diff)
                    if checked.returncode != 0:
                        raise RunnerError("PATCH_APPLY_FAILED", "补丁无法在新建运行工作树中应用")
                    applied = run_git(worktree.path, ["apply", "--whitespace=nowarn", "-"], input_bytes=raw_diff)
                    if applied.returncode != 0:
                        raise RunnerError("PATCH_APPLY_FAILED", "补丁应用失败")
                    outcome = run_pytest(
                        worktree.path, profile, runtime, run_id, repository,
                        cancel_event=cancel_event,
                    )
                    report = worktree.cleanup()
                    if not report.cleaned:
                        _write_cleanup(runtime, run_id, False, report.reason, report.residual_path, "run")
                except RunnerError as exc:
                    elapsed = max(0, int(round((time.perf_counter() - begun) * 1000)))
                    outcome = ExecutionOutcome("failed", (), None, elapsed, (exc.code,))
                finally:
                    if worktree.cleanup_report is None:
                        report = worktree.cleanup()
                        if not report.cleaned:
                            _write_cleanup(runtime, run_id, False, report.reason, report.residual_path, "run")
            _register_evidence(db, runtime, context)
            _persist_patch_result(db, runtime, context, outcome, baseline)
        except Exception:
            # 领取后任何环境或内部异常都必须留下终态，不能永久停在 running。
            try:
                save_outcome_flags(runtime, run_id, "failed", ("WORKER_INTERNAL_ERROR",))
                recovered = replace_run_result(
                    db, run_id, status="failed", elapsed_ms=None, exit_code=None, nodes=[],
                )
                if recovered:
                    with db:
                        state = db.execute(
                            "SELECT t.status FROM tasks t JOIN attempts a ON a.task_id=t.task_id "
                            "JOIN runs r ON r.attempt_id=a.attempt_id WHERE r.run_id=?",
                            (run_id,),
                        ).fetchone()
                        if state is not None and state["status"] not in {"cancelling", "cancelled", "published"}:
                            db.execute(
                                "UPDATE attempts SET status='failed' WHERE attempt_id=(SELECT attempt_id FROM runs WHERE run_id=?)",
                                (run_id,),
                            )
                            db.execute(
                                "UPDATE tasks SET status='failed',version=version+1,finished_at=? WHERE task_id=(SELECT a.task_id FROM attempts a JOIN runs r ON r.attempt_id=a.attempt_id WHERE r.run_id=?)",
                                (utc_now(), run_id),
                            )
            except sqlite3.DatabaseError:
                pass


def recover_runtime(runtime: RunnerRuntime) -> list[str]:
    """应用启动恢复：数据库残留标为 interrupted，并释放有归属记录的遗留工作树。"""
    identifiers = recover_interrupted(runtime)
    orphaned = cleanup_orphan_worktrees(runtime.worktree_root, runtime.config.roots.values())
    for index, failure in enumerate(orphaned.failures):
        _write_cleanup(
            runtime, f"recovery-{time.time_ns()}-{index}", False, failure.reason,
            failure.residual_path, "startup_recovery",
        )
    return identifiers
