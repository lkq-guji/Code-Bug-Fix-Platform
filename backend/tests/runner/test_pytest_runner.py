"""隔离执行练习：真实 Git、真实 pytest、超时、缺失节点与原始工作区保护。"""

from __future__ import annotations

import time
from hashlib import sha256

from app.runner.comparison import compare_nodes
from app.runner.contracts import BaselineNode, PatchCheck, ValidationResult
from app.runner.pytest_runner import _sanitize, prepare_baseline
from app.runner.repository import persist_validation
from app.runner.runtime import RunnerProfile, RunnerRuntime
from app.runner.service import get_run, recover_runtime, start_run
from app.runner.validation import validate_patch
from app.runner.worktree import IsolatedWorktree
from tests.runner.support import CORRECT_DIFF, WRONG_FIX_DIFF, make_practice


def enqueue(workspace, diff: str, key: str):
    """走完整入队流程：静态校验、保存制品、API-07 服务登记并等待后台终态。"""
    with workspace.connect() as db:
        validation = validate_patch(
            workspace.snapshot, ["app/services/page.py"], workspace.target, diff,
            runtime=workspace.runtime, db=db,
        )
        assert validation.passed is True, [item.model_dump() for item in validation.checks if not item.passed]
        patch_id = persist_validation(db, workspace.runtime, "attempt_practice", validation, diff)
        receipt = start_run("attempt_practice", patch_id, "page", key, db=db, runtime=workspace.runtime)
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            detail = get_run(receipt.run_id, db=db, runtime=workspace.runtime)
            if detail.status not in {"queued", "running"}:
                return detail
            time.sleep(0.03)
        raise AssertionError("后台隔离运行未在测试时限内结束")


def runtime_with_profile(workspace, **updates) -> RunnerRuntime:
    """在同一数据库和受控目录上替换受信配置，用于缩短超时或改变测试目标。"""
    old = workspace.runtime.config.profiles["page"]
    updated = old.model_copy(update=updates)
    config = workspace.runtime.config.model_copy(update={"profiles": {"page": updated}})
    return RunnerRuntime(db_path=workspace.db_path, data_dir=workspace.data_dir, config=config)


def test_baseline_collects_complete_node_ids_and_cleans_worktree(tmp_path):
    """原始快照实录一项通过、两项失败，基线完整保留且不触碰用户未跟踪草稿。"""
    # 模拟宿主上层目录存在平台自己的 pytest 配置，子进程不得继承它改变节点名或参数。
    (tmp_path / "pytest.ini").write_text("[pytest]\naddopts = --host-option-must-not-leak\n", encoding="utf-8")
    workspace = make_practice(tmp_path, prepare=True)
    before = workspace.status()
    with workspace.connect() as db:
        run = db.execute(
            "SELECT run_id,status,exit_code FROM runs WHERE attempt_id IS NULL"
        ).fetchone()
        nodes = db.execute(
            "SELECT node_id,outcome FROM test_nodes WHERE run_id=? ORDER BY rowid", (run["run_id"],),
        ).fetchall()
    assert run["status"] == "finished" and run["exit_code"] == 1
    assert [(row["node_id"], row["outcome"]) for row in nodes] == [
        ("tests/test_page.py::test_first_page", "passed"),
        ("tests/test_page.py::test_second_page", "failed"),
        ("tests/test_page.py::test_third_page", "failed"),
    ]
    assert workspace.original_page() == __import__("tests.runner.support", fromlist=["PAGE_SOURCE"]).PAGE_SOURCE
    assert workspace.status() == before
    assert list(workspace.runtime.worktree_root.iterdir()) == []


def test_correct_patch_turns_two_failures_into_passes(tmp_path):
    """人工核对补丁：基线一项通过，补丁后三项全部通过，原仓库状态保持不变。"""
    workspace = make_practice(tmp_path, prepare=True)
    before = workspace.status()
    try:
        detail = enqueue(workspace, CORRECT_DIFF, "practice-correct-01")
    finally:
        workspace.runtime.shutdown()
    assert detail.status == "finished"
    assert (detail.passed, detail.total) == (3, 3)
    assert detail.blockers == [] and detail.added_nodes == []
    assert [(node.before, node.after) for node in detail.nodes] == [
        ("passed", "passed"), ("failed", "passed"), ("failed", "passed"),
    ]
    assert [node.reason for node in detail.nodes] == ["", "原问题修复", "原问题修复"]
    assert workspace.status() == before
    with workspace.connect() as db:
        attempt = db.execute("SELECT status,patch_id,checks FROM attempts WHERE attempt_id='attempt_practice'").fetchone()
        task = db.execute("SELECT status FROM tasks WHERE task_id='task_practice'").fetchone()
        artifacts = db.execute(
            "SELECT kind FROM artifacts WHERE run_id=? ORDER BY kind", (detail.run_id,),
        ).fetchall()
        replay = ValidationResult(
            snapshot=workspace.snapshot, target_symbol=workspace.target, patch_id=attempt["patch_id"],
            sha256=sha256(CORRECT_DIFF.encode()).hexdigest(), passed=True,
            checks=tuple(PatchCheck.model_validate(item) for item in __import__("json").loads(attempt["checks"])),
        )
        # 同一制品重复登记保持幂等，不得把已经 passed 的轮次重置回 validated。
        assert persist_validation(db, workspace.runtime, "attempt_practice", replay, CORRECT_DIFF) == attempt["patch_id"]
        replayed_status = db.execute(
            "SELECT status FROM attempts WHERE attempt_id='attempt_practice'"
        ).fetchone()["status"]
    assert attempt["status"] == "passed" and task["status"] == "review"
    assert replayed_status == "passed"
    assert [row["kind"] for row in artifacts] == ["junit", "log"]
    junit = (workspace.runtime.artifact_root / "runs" / detail.run_id / "junit.xml").read_bytes()
    assert b"hostname=" not in junit and b"test_first_page" in junit
    assert list(workspace.runtime.worktree_root.iterdir()) == []


def test_still_failing_patch_is_finished_but_blocked(tmp_path):
    """运行正常结束不等于修复合格：第二、三项仍失败时保留证据并阻断提交。"""
    workspace = make_practice(tmp_path, prepare=True)
    try:
        detail = enqueue(workspace, WRONG_FIX_DIFF, "practice-wrong-0001")
    finally:
        workspace.runtime.shutdown()
    assert detail.status == "finished"
    assert (detail.passed, detail.total) == (1, 3)
    assert [node.after for node in detail.nodes] == ["failed", "passed", "failed"]
    assert [node.reason for node in detail.nodes] == ["新增失败", "原问题修复", "仍然失败"]
    assert any(item.startswith("REGRESSION:") for item in detail.blockers)
    assert any(item.startswith("STILL_FAILING:") for item in detail.blockers)
    with workspace.connect() as db:
        attempt = db.execute("SELECT status FROM attempts WHERE attempt_id='attempt_practice'").fetchone()
    assert attempt["status"] == "failed"


def test_timeout_kills_process_and_marks_unfinished_node_missing(tmp_path):
    """含慢用例的练习仓库在 1 秒上限超时，已完成三项保留，慢节点补 missing。"""
    workspace = make_practice(tmp_path, timeout_seconds=15, prepare=True, slow_seconds=2)
    workspace.runtime = runtime_with_profile(workspace, timeout_seconds=1)
    try:
        detail = enqueue(workspace, CORRECT_DIFF, "practice-timeout-1")
    finally:
        workspace.runtime.shutdown()
    assert detail.status == "timed_out"
    assert (detail.passed, detail.total) == (3, 4)
    slow = next(node for node in detail.nodes if node.node_id.endswith("::test_slow_path"))
    assert slow.after == "missing" and slow.duration_ms is None
    assert "RUN_TIMED_OUT" in detail.blockers
    assert list(workspace.runtime.worktree_root.iterdir()) == []


def test_collection_failure_is_failed_not_finished(tmp_path):
    """配置指向不存在的测试时进程非零退出，零项执行绝不能报告 finished。"""
    workspace = make_practice(tmp_path, prepare=True)
    workspace.runtime = runtime_with_profile(workspace, pytest_args=("-q", "tests/not_found.py"))
    try:
        detail = enqueue(workspace, CORRECT_DIFF, "practice-missing-1")
    finally:
        workspace.runtime.shutdown()
    assert detail.status == "failed"
    assert detail.passed == 0 and detail.total == 3
    assert all(node.after == "missing" for node in detail.nodes)
    assert "RUN_FAILED" in detail.blockers
    assert any(flag in detail.blockers for flag in {"NO_TESTS", "COLLECTION_ERROR", "JUNIT_INVALID"})


def test_comparison_keeps_frozen_denominator_and_added_nodes_separate():
    """基线十项实跑九项仍以十为分母；新增通过不抬高分子，参数化完整名分别对照。"""
    baseline = [
        BaselineNode(node_id=f"tests/test_x.py::test_case[{index}]", outcome="passed", duration_ms=1)
        for index in range(10)
    ]
    actual = [
        BaselineNode(node_id=baseline[index].node_id, outcome="passed", duration_ms=2)
        for index in range(9)
    ]
    actual.append(BaselineNode(node_id="tests/test_y.py::test_case[1]", outcome="passed", duration_ms=3))
    detail = compare_nodes("run_unit", "finished", baseline, actual)
    assert detail.total == 10 and detail.passed == 9 and len(detail.nodes) == 10
    assert detail.nodes[-1].after == "missing" and detail.nodes[-1].duration_ms is None
    assert "MISSING:tests/test_x.py::test_case[9]" in detail.blockers
    assert len(detail.added_nodes) == 1 and detail.added_nodes[0].before == "missing"
    # 跨文件同名短函数与不同参数后缀必须各自保留。
    assert len({node.node_id for node in detail.nodes}) == 10


def test_added_failing_node_blocks_even_when_all_baseline_nodes_pass():
    """基线节点全通过也不能掩盖新增失败；新增项单列并进入阻断原因。"""
    baseline = [BaselineNode(node_id="tests/test_page.py::test_existing", outcome="passed", duration_ms=1)]
    actual = [
        BaselineNode(node_id=baseline[0].node_id, outcome="passed", duration_ms=1),
        BaselineNode(node_id="tests/test_new.py::test_added_regression", outcome="failed", duration_ms=2, reason="断言失败"),
    ]
    detail = compare_nodes("run_added", "finished", baseline, actual)
    assert (detail.passed, detail.total) == (1, 1)
    assert len(detail.added_nodes) == 1
    assert detail.added_nodes[0].after == "failed"
    assert "ADDED_NODE_FAILED:tests/test_new.py::test_added_regression" in detail.blockers


def test_worktrees_have_unique_ownership_and_cleanup_is_targeted(tmp_path):
    """同时存在两个隔离目录时，只释放本对象登记的工作树，不误删其他任务目录。"""
    workspace = make_practice(tmp_path, prepare=False)
    before = workspace.status()
    first = IsolatedWorktree(workspace.repository, workspace.runtime.worktree_root, workspace.revision, prefix="first")
    second = IsolatedWorktree(workspace.repository, workspace.runtime.worktree_root, workspace.revision, prefix="second")
    first.create()
    second.create()
    try:
        assert first.path != second.path and first.path.is_dir() and second.path.is_dir()
        assert first.cleanup().cleaned is True
        assert not first.path.exists() and second.path.is_dir()
    finally:
        if first.path.exists():
            first.cleanup()
        second.cleanup()
    assert not second.path.exists()
    assert workspace.status() == before


def test_log_sanitizer_redacts_tokens_and_local_paths(tmp_path):
    """失败日志中的常见令牌、授权头和本机根路径在落盘前被替换为占位符。"""
    workspace = make_practice(tmp_path, prepare=False)
    token = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2"
    raw = (
        f"Authorization: Bearer abcdefghijklmnop.qrstuv\n"
        f"api_key=very-secret-value token={token}\nfile={workspace.data_dir}\\runs\\x\\junit.xml\n"
    )
    cleaned = _sanitize(raw, (workspace.data_dir,))
    assert "very-secret-value" not in cleaned and token not in cleaned
    assert "abcdefghijklmnop" not in cleaned and str(workspace.data_dir) not in cleaned
    assert "<redacted>" in cleaned and "<isolated>" in cleaned


def test_cancel_interrupts_running_pytest_and_does_not_advance_task(tmp_path):
    """运行中取消立即终止进程树并清理；运行记 interrupted，轮次和取消中的任务不被推进。"""
    workspace = make_practice(tmp_path, timeout_seconds=15, prepare=True, slow_seconds=2)
    try:
        with workspace.connect() as db:
            validation = validate_patch(
                workspace.snapshot, ["app/services/page.py"], workspace.target, CORRECT_DIFF,
                runtime=workspace.runtime, db=db,
            )
            patch_id = persist_validation(db, workspace.runtime, "attempt_practice", validation, CORRECT_DIFF)
            receipt = start_run(
                "attempt_practice", patch_id, "page", "practice-cancel-1", db=db, runtime=workspace.runtime,
            )
        # 等探针证明 pytest 已收集慢用例并开始运行，再模拟组长 API-14 登记 cancelling。
        probe = workspace.runtime.artifact_root / "runs" / receipt.run_id / "probe.json"
        deadline = time.monotonic() + 10
        started = False
        while time.monotonic() < deadline:
            try:
                state = __import__("json").loads(probe.read_text(encoding="utf-8"))
                phases = state.get("phases", {})
                started = len(state.get("collected", [])) == 4 and any(
                    "setup" in value for value in phases.values()
                )
            except (OSError, ValueError, AttributeError):
                started = False
            if started:
                break
            time.sleep(0.03)
        assert started is True
        with workspace.connect() as db, db:
            db.execute("UPDATE tasks SET status='cancelling',version=version+1 WHERE task_id='task_practice'")
        assert workspace.runtime.request_cancel(receipt.run_id) is True
        with workspace.connect() as db:
            deadline = time.monotonic() + 8
            detail = get_run(receipt.run_id, db=db, runtime=workspace.runtime)
            while time.monotonic() < deadline and detail.status in {"queued", "running"}:
                time.sleep(0.03)
                detail = get_run(receipt.run_id, db=db, runtime=workspace.runtime)
            assert detail.status == "interrupted"
            assert {"RUN_INTERRUPTED", "RUN_CANCELLED"} <= set(detail.blockers)
            attempt_status = db.execute(
                "SELECT status FROM attempts WHERE attempt_id='attempt_practice'"
            ).fetchone()["status"]
            task_status = db.execute("SELECT status FROM tasks WHERE task_id='task_practice'").fetchone()["status"]
        assert attempt_status == "testing" and task_status == "cancelling"
        assert workspace.runtime.request_cancel(receipt.run_id) is False
        assert list(workspace.runtime.worktree_root.iterdir()) == []
    finally:
        workspace.runtime.shutdown()


def test_startup_recovery_removes_only_owned_orphan_worktree(tmp_path):
    """模拟进程在清理前退出：启动恢复凭归属记录释放孤立目录，保留原仓库用户文件。"""
    workspace = make_practice(tmp_path, prepare=False)
    before = workspace.status()
    orphan = IsolatedWorktree(workspace.repository, workspace.runtime.worktree_root, workspace.revision, prefix="orphan")
    orphan.create()
    assert orphan.path.is_dir() and orphan.lease_path.is_file()
    identifiers = recover_runtime(workspace.runtime)
    assert identifiers == []
    assert not orphan.path.exists() and not orphan.lease_path.exists()
    assert workspace.status() == before


def test_late_test_result_never_overwrites_cancelled_task(tmp_path):
    """任务已取消而进程仍正常结束：保留迟到运行证据，但不把轮次或任务推进为通过。"""
    workspace = make_practice(tmp_path, timeout_seconds=15, prepare=True, slow_seconds=1)
    try:
        with workspace.connect() as db:
            validation = validate_patch(
                workspace.snapshot, ["app/services/page.py"], workspace.target, CORRECT_DIFF,
                runtime=workspace.runtime, db=db,
            )
            patch_id = persist_validation(db, workspace.runtime, "attempt_practice", validation, CORRECT_DIFF)
            receipt = start_run(
                "attempt_practice", patch_id, "page", "practice-late-result", db=db, runtime=workspace.runtime,
            )
        probe = workspace.runtime.artifact_root / "runs" / receipt.run_id / "probe.json"
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and not probe.exists():
            time.sleep(0.03)
        assert probe.exists()
        # 故意不发送取消信号，模拟取消登记之后仍到达的完整测试结果。
        with workspace.connect() as db, db:
            db.execute("UPDATE tasks SET status='cancelled',version=version+1 WHERE task_id='task_practice'")
        with workspace.connect() as db:
            deadline = time.monotonic() + 10
            detail = get_run(receipt.run_id, db=db, runtime=workspace.runtime)
            while time.monotonic() < deadline and detail.status in {"queued", "running"}:
                time.sleep(0.03)
                detail = get_run(receipt.run_id, db=db, runtime=workspace.runtime)
            assert detail.status == "finished" and (detail.passed, detail.total) == (4, 4)
            task = db.execute("SELECT status,version FROM tasks WHERE task_id='task_practice'").fetchone()
            attempt_status = db.execute(
                "SELECT status FROM attempts WHERE attempt_id='attempt_practice'"
            ).fetchone()["status"]
        assert task["status"] == "cancelled" and task["version"] == 4
        assert attempt_status == "testing"
        assert list(workspace.runtime.worktree_root.iterdir()) == []
    finally:
        workspace.runtime.shutdown()
