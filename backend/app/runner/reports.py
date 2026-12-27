"""评测清单冻结、逐例统计、指标复算与 JSON/Markdown 同源导出。"""

from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from typing import Literal

from app.api.common import ApiError
from app.config import Settings
from app.domain.evaluation import CaseResult, CreateSuite, Metric, SuiteReceipt, SuiteReport
from app.runner.comparison import compare_nodes
from app.runner.reference_score import reference_accuracy
from app.runner.repository import utc_now
from app.storage import connect


@dataclass(frozen=True)
class _CaseBundle:
    """一个冻结用例的最终轮次、选定运行和已对齐结果。"""

    case_id: str
    task_id: str
    task_status: str
    revision: str
    status: str
    result: CaseResult
    run_id: str | None
    run_status: str | None
    passed: int
    total: int
    blockers: tuple[str, ...]
    elapsed: int | None
    ignored_interruptions: tuple[str, ...]


def _canonical(value: object) -> str:
    """生成稳定 UTF-8 JSON 用于请求摘要和清单摘要。"""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _request_hash(body: CreateSuite) -> str:
    """API-15 幂等摘要覆盖名称、仓库与完整用例字段。"""
    return sha256(_canonical(body.model_dump(mode="json")).encode("utf-8")).hexdigest()


def create_suite(
    db: sqlite3.Connection,
    body: CreateSuite,
    idempotency_key: str,
    *,
    actor: str = "local",
) -> SuiteReceipt:
    """验证任务归属并冻结排序后的清单，请求键与清单摘要共同防止重复版本。"""
    action = f"api_15:create_suite:{body.repo_id}"
    payload_hash = _request_hash(body)
    try:
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute(
            "SELECT payload_hash,result_ref FROM request_keys WHERE actor=? AND action=? AND request_key=?",
            (actor, action, idempotency_key),
        ).fetchone()
        if existing is not None:
            if existing["payload_hash"] != payload_hash:
                db.rollback()
                raise ApiError(409, "KEY_REUSED", "同一请求键不能用于不同的评测清单")
            suite = db.execute(
                "SELECT suite_id,manifest_hash FROM suites WHERE suite_id=?", (existing["result_ref"],),
            ).fetchone()
            count = db.execute("SELECT count(*) FROM suite_cases WHERE suite_id=?", (existing["result_ref"],)).fetchone()[0]
            db.rollback()
            if suite is None:
                raise ApiError(503, "SUITE_STATE_INVALID", "已登记的评测清单不可读取")
            return SuiteReceipt(suite_id=suite["suite_id"], case_count=count, manifest_hash=suite["manifest_hash"])

        repository = db.execute("SELECT repo_id,revision FROM repositories WHERE repo_id=?", (body.repo_id,)).fetchone()
        if repository is None:
            raise ApiError(404, "REPO_UNKNOWN", "找不到登记仓库")
        for item in body.cases:
            task = db.execute(
                """
                SELECT t.task_id,i.profile FROM tasks t JOIN indexes_registry i ON i.index_id=t.index_id
                WHERE t.task_id=? AND i.repo_id=?
                """,
                (item.task_id, body.repo_id),
            ).fetchone()
            if task is None:
                raise ApiError(409, "SUITE_CONFLICT", "用例任务不存在或不属于所选仓库", field="cases")

        ordered = sorted(body.cases, key=lambda item: item.case_id)
        manifest = {
            "repo_id": body.repo_id,
            "revision": repository["revision"],
            "cases": [item.model_dump(mode="json") for item in ordered],
        }
        manifest_hash = sha256(_canonical(manifest).encode("utf-8")).hexdigest()
        duplicate = db.execute("SELECT suite_id FROM suites WHERE manifest_hash=?", (manifest_hash,)).fetchone()
        if duplicate is not None:
            raise ApiError(409, "SUITE_CONFLICT", "相同仓库版本与用例清单已经冻结，请复用原套件")

        suite_id = "suite_" + uuid.uuid4().hex[:24]
        db.execute(
            "INSERT INTO suites(suite_id,repo_id,name,created_at,manifest_hash) VALUES (?,?,?,?,?)",
            (suite_id, body.repo_id, body.name, utc_now(), manifest_hash),
        )
        db.executemany(
            "INSERT INTO suite_cases(suite_id,case_id,task_id,truth_ref,source_type) VALUES (?,?,?,?,?)",
            [(suite_id, item.case_id, item.task_id, item.truth_ref, item.source_type) for item in ordered],
        )
        db.execute(
            "INSERT INTO request_keys(actor,action,request_key,payload_hash,result_ref) VALUES (?,?,?,?,?)",
            (actor, action, idempotency_key, payload_hash, suite_id),
        )
        db.commit()
        return SuiteReceipt(suite_id=suite_id, case_count=len(ordered), manifest_hash=manifest_hash)
    except ApiError:
        if db.in_transaction:
            db.rollback()
        raise
    except sqlite3.IntegrityError as exc:
        if db.in_transaction:
            db.rollback()
        raise ApiError(409, "SUITE_CONFLICT", "评测清单与已有记录冲突") from exc
    except sqlite3.OperationalError as exc:
        if db.in_transaction:
            db.rollback()
        raise ApiError(503, "DATABASE_BUSY", "评测清单登记暂时繁忙，请保留请求键重试", retryable=True) from exc


def _node_rows(db: sqlite3.Connection, run_id: str | None) -> list[dict[str, object]]:
    """按写入顺序读取节点，保留参数化 node_id 原文。"""
    if run_id is None:
        return []
    rows = db.execute(
        "SELECT node_id,outcome,duration_ms,reason FROM test_nodes WHERE run_id=? ORDER BY rowid", (run_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def _select_run(db: sqlite3.Connection, attempt_id: str) -> tuple[sqlite3.Row | None, list[str]]:
    """优先最后一次完整运行，随后中断或异常运行单列而不覆盖完整证据。"""
    finished = db.execute(
        "SELECT rowid AS position,run_id,status,elapsed_ms FROM runs "
        "WHERE attempt_id=? AND status='finished' ORDER BY rowid DESC LIMIT 1",
        (attempt_id,),
    ).fetchone()
    later = db.execute(
        """
        SELECT rowid AS position,run_id,status FROM runs
        WHERE attempt_id=? AND status IN ('failed','timed_out','interrupted') ORDER BY rowid
        """,
        (attempt_id,),
    ).fetchall()
    if finished is not None:
        return finished, [
            f"{row['run_id']}({row['status']})" for row in later if row["position"] > finished["position"]
        ]
    terminal = db.execute(
        """
        SELECT run_id,status,elapsed_ms FROM runs
        WHERE attempt_id=? AND status IN ('failed','timed_out','interrupted') ORDER BY rowid DESC LIMIT 1
        """,
        (attempt_id,),
    ).fetchone()
    return terminal, []


def _evidence(db: sqlite3.Connection, run_id: str | None) -> list[str]:
    """只返回已登记制品的仓库相对引用，不读取或回显参考答案。"""
    if run_id is None:
        return []
    rows = db.execute(
        "SELECT relative_path FROM artifacts WHERE run_id=? ORDER BY kind,artifact_id", (run_id,),
    ).fetchall()
    return [row["relative_path"] for row in rows]


def _bundle_for_case(db: sqlite3.Connection, suite_case: sqlite3.Row) -> _CaseBundle:
    """把一个冻结任务归并到最终轮次，并计算与 API-08 一致的前后对照。"""
    task = db.execute(
        """
        SELECT t.task_id,t.status AS task_status,t.baseline_id,r.revision
        FROM tasks t JOIN indexes_registry i ON i.index_id=t.index_id
        JOIN repositories r ON r.repo_id=i.repo_id WHERE t.task_id=?
        """,
        (suite_case["task_id"],),
    ).fetchone()
    if task is None:
        return _CaseBundle(
            suite_case["case_id"], suite_case["task_id"], "missing", "", "failed",
            CaseResult(task_id=suite_case["task_id"], status="failed", revision=None, evidence=[]),
            None, None, 0, 0, ("TASK_RECORD_MISSING",), None, (),
        )
    attempt = db.execute(
        "SELECT attempt_id,status FROM attempts WHERE task_id=? ORDER BY seq DESC LIMIT 1", (task["task_id"],),
    ).fetchone()
    if attempt is None:
        if task["task_status"] in {"interrupted", "cancelled", "cancelling"}:
            status = "interrupted"
        elif task["task_status"] in {"failed", "rejected"}:
            status = "failed"
        else:
            status = "pending"
        return _CaseBundle(
            suite_case["case_id"], task["task_id"], task["task_status"], task["revision"], status,
            CaseResult(task_id=task["task_id"], status=status, revision=task["revision"], evidence=[]),
            None, None, 0, 0, (), None, (),
        )

    selected, ignored = _select_run(db, attempt["attempt_id"])
    if selected is None:
        if task["task_status"] in {"interrupted", "cancelled", "cancelling"}:
            status = "interrupted"
        elif task["task_status"] in {"failed", "rejected"}:
            status = "failed"
        else:
            status = "pending"
        return _CaseBundle(
            suite_case["case_id"], task["task_id"], task["task_status"], task["revision"], status,
            CaseResult(task_id=task["task_id"], status=status, revision=task["revision"], evidence=[]),
            None, None, 0, 0, (), None, (),
        )

    mapping = {"finished": "finished", "failed": "failed", "timed_out": "failed", "interrupted": "interrupted"}
    status = mapping[selected["status"]]
    evidence = _evidence(db, selected["run_id"])
    result = CaseResult(task_id=task["task_id"], status=status, revision=task["revision"], evidence=evidence)
    baseline_id = task["baseline_id"]
    baseline = _node_rows(db, baseline_id)
    actual = _node_rows(db, selected["run_id"])
    passed = 0
    total = 0
    blockers: tuple[str, ...] = ()
    if baseline:
        from app.runner.contracts import BaselineNode

        baseline_nodes = tuple(BaselineNode.model_validate(row) for row in baseline)
        actual_nodes = tuple(BaselineNode.model_validate({**row, "reason": row["reason"] or ""}) for row in actual)
        detail = compare_nodes(selected["run_id"], selected["status"], baseline_nodes, actual_nodes)
        passed, total, blockers = detail.passed, detail.total, tuple(detail.blockers)
    return _CaseBundle(
        suite_case["case_id"], task["task_id"], task["task_status"], task["revision"], status, result,
        selected["run_id"], selected["status"], passed, total, blockers, selected["elapsed_ms"], tuple(ignored),
    )


def _parse_time(value: str | None) -> datetime | None:
    """解析数据库中的 UTC ISO 时间，兼容末尾 Z。"""
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _has_text(value: object) -> bool:
    """判断影响面或回滚说明是否包含非空内容，空数组和对象不算填写。"""
    if value is None:
        return False
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return False
        try:
            return _has_text(json.loads(stripped))
        except json.JSONDecodeError:
            return True
    if isinstance(value, (list, dict)):
        return bool(value)
    return True


def _metric(numerator: int, denominator: int, reason: str) -> Metric:
    """统一处理零分母，避免报告层自行除法或伪造 0%。"""
    return Metric(numerator=numerator, denominator=denominator, reason=None if denominator else reason)


def build_report(db: sqlite3.Connection, suite_id: str) -> SuiteReport:
    """从冻结清单和真实运行记录复算，不采信前端传入的聚合值。"""
    suite = db.execute("SELECT suite_id FROM suites WHERE suite_id=?", (suite_id,)).fetchone()
    if suite is None:
        raise ApiError(404, "SUITE_UNKNOWN", "找不到对应评测套件")
    rows = db.execute(
        "SELECT case_id,task_id FROM suite_cases WHERE suite_id=? ORDER BY case_id", (suite_id,),
    ).fetchall()
    generated = {row[0] for row in db.execute(
        """SELECT c.task_id FROM suite_cases c JOIN tasks t ON t.task_id=c.task_id
           JOIN indexes_registry i ON i.index_id=t.index_id
           WHERE c.suite_id=? AND i.profile='auto_checks'""", (suite_id,))}
    bundles = [_bundle_for_case(db, row) for row in rows]
    exceptions: list[str] = []
    for bundle in bundles:
        if bundle.status == "pending":
            exceptions.append(f"{bundle.task_id}: 尚未产生可用运行记录")
        elif bundle.status == "interrupted":
            exceptions.append(f"{bundle.task_id}: 最终轮次运行被中断")
        elif bundle.run_status in {"failed", "timed_out"}:
            exceptions.append(f"{bundle.task_id}: 测试运行异常（{bundle.run_status}）")
        for ignored in bundle.ignored_interruptions:
            exceptions.append(f"{bundle.task_id}: 已保留最后一次完整记录，忽略后续异常运行 {ignored}")
        for blocker in bundle.blockers:
            if bundle.run_status == "finished" and blocker.split(":", 1)[0] in {
                "REGRESSION", "REGRESSION_SKIPPED", "STILL_FAILING", "MISSING", "NOT_PASSED", "ADDED_NODE_FAILED",
            }:
                exceptions.append(f"{bundle.task_id}: {blocker}")

    measured = [item for item in bundles if item.total > 0 and item.run_status in {"finished", "failed", "timed_out", "interrupted"}]
    passed = sum(item.passed for item in measured)
    total = sum(item.total for item in measured)
    original = [item for item in measured if item.task_id not in generated]
    local_pass = _metric(sum(i.passed for i in original), sum(i.total for i in original),
                         "没有项目自带测试，自动生成的用例单独统计" if generated else "没有可统计的隔离测试节点")

    durations: list[int] = []
    for bundle in bundles:
        if bundle.status not in {"finished", "failed"}:
            continue
        timestamps = db.execute("SELECT created_at,finished_at FROM tasks WHERE task_id=?", (bundle.task_id,)).fetchone()
        if timestamps is None:
            continue
        start, end = _parse_time(timestamps["created_at"]), _parse_time(timestamps["finished_at"])
        if start is not None and end is not None and end >= start:
            durations.append(int((end - start).total_seconds() * 1000))
    mean_duration = _metric(sum(durations), len(durations), "没有具备起止时间的终态任务")

    task_ids = [item.task_id for item in bundles]
    produced = 0
    complete = 0
    if task_ids:
        placeholders = ",".join("?" for _ in task_ids)
        attempts = db.execute(
            f"""
            SELECT a.impact,a.rollback FROM attempts a JOIN tasks t ON t.task_id=a.task_id
            WHERE t.task_id IN ({placeholders})
              AND (a.patch_id IS NOT NULL OR EXISTS (
                SELECT 1 FROM artifacts x WHERE x.attempt_id=a.attempt_id AND x.kind='diff'
              ))
            """,
            task_ids,
        ).fetchall()
        produced = len(attempts)
        complete = sum(_has_text(row["impact"]) and _has_text(row["rollback"]) for row in attempts)
    coverage = _metric(complete, produced, "冻结任务尚未产生差异轮次")
    unavailable_location = "尚未冻结定位预测与对应人工标注，不计算该指标"
    metrics = {
        "local_test_pass_rate": local_pass,
        "mean_resolution_time_ms": mean_duration,
        "impact_rollback_coverage": coverage,
        "symbol_reference_accuracy": reference_accuracy(db, suite_id),
        "first_function_hit_rate": _metric(0, 0, unavailable_location),
    }
    if generated:
        metrics["generated_test_pass_rate"] = _metric(
            passed - local_pass.numerator, total - local_pass.denominator, "尚无自动测试结果")
    if local_pass.denominator == 0 and not generated:
        exceptions.append("local_test_pass_rate: 分母为零，无法计算")
    if mean_duration.denominator == 0:
        exceptions.append("mean_resolution_time_ms: 分母为零，无法计算")
    if coverage.denominator == 0:
        exceptions.append("impact_rollback_coverage: 分母为零，无法计算")

    # 同一冻结清单采用稳定排序；状态 finished 仅表示选定运行结束，不冒称定位正确。
    cases = [item.result for item in sorted(bundles, key=lambda bundle: bundle.task_id)]
    completed = sum(item.status in {"finished", "failed"} for item in bundles)
    return SuiteReport(
        suite_id=suite_id,
        total_cases=len(bundles),
        completed=completed,
        cases=cases,
        passed=passed,
        total=total,
        exceptions=exceptions,
        metrics=metrics,
    )


def render_markdown(report: SuiteReport) -> str:
    """由同一结构化报告生成 Markdown，数字与 JSON 导出不会出现两套口径。"""
    lines = [
        f"# 评测报告：{report.suite_id}",
        "",
        f"- 用例总数：{report.total_cases}",
        f"- 已完成：{report.completed}",
        f"- 局部测试通过：{report.passed} / {report.total}",
        "",
        "## 指标",
        "",
        "| 指标 | 分子 | 分母 | 数值 | 说明 |",
        "| --- | ---: | ---: | ---: | --- |",
    ]
    if "generated_test_pass_rate" in report.metrics:
        lines[4] = f"- 全部检查通过：{report.passed} / {report.total}（自动生成用例单独统计，可能仅覆盖语法）"
        lines.insert(5, "- generated_test_pass_rate 为平台生成的测试，未计入项目自带测试通过率。")
    for name, metric in report.metrics.items():
        rendered = "不可计算" if metric.value is None else f"{metric.value:.6f}"
        reason = (metric.reason or "").replace("|", "\\|").replace("\n", " ")
        lines.append(f"| {name} | {metric.numerator} | {metric.denominator} | {rendered} | {reason} |")
    lines.extend([
        "",
        "## 逐例结果",
        "",
        "| 任务编号 | 状态 | 仓库版本 | 脱敏证据引用 |",
        "| --- | --- | --- | --- |",
    ])
    for case in report.cases:
        evidence = "<br>".join(case.evidence) if case.evidence else "无"
        revision = case.revision or "未登记"
        lines.append(f"| {case.task_id} | {case.status} | {revision} | {evidence} |")
    lines.extend(["", "## 未完成项与异常", ""])
    if report.exceptions:
        lines.extend(f"- {item}" for item in report.exceptions)
    else:
        lines.append("无。")
    lines.extend(["", "> 本报告仅根据冻结清单与已登记的真实运行记录复算；未完成项不伪造结果。", ""])
    return "\n".join(lines)


def export_report(
    suite_id: str,
    output_format: Literal["json", "md"],
    *,
    db: sqlite3.Connection | None = None,
) -> SuiteReport | str:
    """读取冻结清单；JSON 返回结构化报告，Markdown 返回 UTF-8 下载正文。"""
    owns_db = db is None
    connection = db if db is not None else connect(Settings().db_path)
    try:
        try:
            report = build_report(connection, suite_id)
        except sqlite3.DatabaseError as exc:
            raise ApiError(503, "DATABASE_UNAVAILABLE", "评测记录暂时不可读取", retryable=True) from exc
        return render_markdown(report) if output_format == "md" else report
    finally:
        if owns_db:
            connection.close()
