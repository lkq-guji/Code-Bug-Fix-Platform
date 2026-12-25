"""把基线和本轮实际节点按完整 node_id 对齐，并给出可解释的阻断原因。"""

from __future__ import annotations

from collections.abc import Sequence

from app.domain.evaluation import NodeComparison, RunDetail
from app.runner.contracts import BaselineNode

TERMINAL_RUN_STATUSES = {"finished", "failed", "timed_out", "interrupted"}
_MISSING_REASONS = {
    "finished": "节点未执行",
    "failed": "运行异常，节点未完成",
    "timed_out": "运行超时，节点未完成",
    "interrupted": "运行被中断，节点未完成",
}


def _comparison_reason(before: str, after: str, observed: str) -> str:
    """把机器结果翻译成对照含义，避免把绝对路径或原始断言文本暴露给页面。"""
    if after == "passed":
        if before in {"failed", "error"}:
            return "原问题修复"
        if before == "skipped":
            return "跳过转通过"
        return ""
    if after == "failed":
        if before == "passed":
            return "新增失败"
        if before in {"failed", "error"}:
            return "仍然失败"
        return observed or "失败"
    if after == "error":
        if before == "passed":
            return "新增执行错误"
        if before in {"failed", "error"}:
            return "仍然失败"
        return observed or "执行错误"
    if after == "skipped":
        if before == "passed":
            return "由通过变为跳过"
        if before in {"failed", "error"}:
            return "仍未通过（本轮跳过）"
        return observed or "跳过"
    return observed or _MISSING_REASONS.get(after, "")


def compare_nodes(
    run_id: str,
    status: str,
    baseline: Sequence[BaselineNode],
    actual: Sequence[BaselineNode],
) -> RunDetail:
    """返回稳定排序的逐项对照；终态补齐 missing，新增节点不进入通过率分母。"""
    actual_by_id = {node.node_id: node for node in actual}
    if len(actual_by_id) != len(actual):
        raise ValueError("本轮实际结果包含重复节点")
    expected_ids = {node.node_id for node in baseline}
    terminal = status in TERMINAL_RUN_STATUSES
    comparisons: list[NodeComparison] = []
    blockers: list[str] = []

    if status == "failed":
        blockers.append("RUN_FAILED")
    elif status == "timed_out":
        blockers.append("RUN_TIMED_OUT")
    elif status == "interrupted":
        blockers.append("RUN_INTERRUPTED")

    for expected in baseline:
        observed = actual_by_id.get(expected.node_id)
        if observed is None:
            if not terminal:
                continue
            after = "missing"
            duration_ms = None
            reason = _MISSING_REASONS.get(status, "节点未完成")
        else:
            after = observed.outcome
            duration_ms = observed.duration_ms
            reason = _comparison_reason(expected.outcome, after, observed.reason)
        comparisons.append(NodeComparison(
            node_id=expected.node_id,
            before=expected.outcome,
            after=after,
            duration_ms=duration_ms,
            reason=reason,
        ))
        if status != "finished":
            continue
        if after == "missing":
            blockers.append(f"MISSING:{expected.node_id}")
        elif after == "passed":
            continue
        elif expected.outcome == "passed" and after in {"failed", "error"}:
            blockers.append(f"REGRESSION:{expected.node_id}")
        elif expected.outcome == "passed" and after == "skipped":
            blockers.append(f"REGRESSION_SKIPPED:{expected.node_id}")
        elif expected.outcome in {"failed", "error"}:
            blockers.append(f"STILL_FAILING:{expected.node_id}")
        elif expected.outcome == "skipped" and after == "skipped":
            continue
        else:
            blockers.append(f"NOT_PASSED:{expected.node_id}")

    added_nodes: list[NodeComparison] = []
    if terminal:
        for node_id, observed in actual_by_id.items():
            if node_id in expected_ids:
                continue
            label = f"新增节点：{observed.reason}" if observed.reason else "新增节点"
            added_nodes.append(NodeComparison(
                node_id=node_id, before="missing", after=observed.outcome,
                duration_ms=observed.duration_ms, reason=label,
            ))
            if status == "finished" and observed.outcome in {"failed", "error"}:
                blockers.append(f"ADDED_NODE_FAILED:{node_id}")

    if status == "finished":
        if any(item.after == "missing" for item in comparisons):
            pass  # 具体缺失节点已逐项写入阻断列表。
        elif len(comparisons) != len(baseline):
            blockers.append("BASELINE_INCOMPLETE")

    passed = sum(item.after == "passed" for item in comparisons)
    return RunDetail(
        run_id=run_id,
        status=status,
        passed=passed,
        total=len(baseline),
        nodes=comparisons,
        added_nodes=added_nodes,
        blockers=blockers,
    )
