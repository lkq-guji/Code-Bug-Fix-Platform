"""API-15 冻结清单与 API-10 指标复算、脱敏证据和 JSON/Markdown 一致性。"""

from __future__ import annotations

import time

import pytest
from httpx import ASGITransport, AsyncClient

from app.config import Settings
from app.domain.evaluation import CreateSuite, SuiteCase
from app.main import create_app
from app.runner import reports
from app.runner.repository import persist_validation, utc_now
from app.runner.runtime import RunnerRuntime
from app.runner.service import get_run, start_run
from app.runner.validation import validate_patch
from tests.runner.support import CORRECT_DIFF, make_practice

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


def app_for(workspace, runtime=None):
    settings = Settings(
        db_path=workspace.db_path, runner_data_dir=workspace.data_dir,
        roots=workspace.runtime.config.roots, accounts_path=workspace.data_dir / "accounts.json",
        runner_config=workspace.data_dir / "unused.json",
    )
    return create_app(settings, runner=runtime or workspace.runtime)


def finish_correct_run(workspace) -> str:
    """运行一次正确补丁，返回实际补丁运行编号。"""
    with workspace.connect() as db:
        validation = validate_patch(
            workspace.snapshot, ["app/services/page.py"], workspace.target, CORRECT_DIFF,
            runtime=workspace.runtime, db=db,
        )
        patch_id = persist_validation(db, workspace.runtime, "attempt_practice", validation, CORRECT_DIFF)
        receipt = start_run("attempt_practice", patch_id, "page", "report-run-0001", db=db, runtime=workspace.runtime)
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            detail = get_run(receipt.run_id, db=db, runtime=workspace.runtime)
            if detail.status not in {"queued", "running"}:
                return receipt.run_id
            time.sleep(0.03)
        raise AssertionError("后台运行未结束")


def add_pending_task(workspace) -> None:
    """登记同仓库下另一个尚无运行记录的任务。"""
    with workspace.connect() as db, db:
        db.execute(
            """
            INSERT INTO tasks(task_id,index_id,issue,expected,status,version,created_at)
            VALUES ('task_pending','index_practice','另一个待处理问题','等待验证','locating',1,?)
            """,
            (utc_now(),),
        )


async def test_suite_freeze_idempotency_conflicts_and_report_export(tmp_path):
    """API-15 冻结排序清单；API-10 只统计已终态运行，证据不含参考答案。"""
    workspace = make_practice(tmp_path, prepare=True)
    run_id = finish_correct_run(workspace)
    add_pending_task(workspace)
    # 模拟组长完成影响与回滚说明，报告应能复算为 1/1。
    with workspace.connect() as db, db:
        db.execute(
            "UPDATE attempts SET impact=?,rollback=? WHERE attempt_id='attempt_practice'",
            ('["app.services.page.offset"]', "在修复提交上执行 git revert <修复提交> 并复跑 page 清单"),
        )
    # 结束上一轮同步执行的后台线程，HTTP 应用继续使用同一数据库与配置。
    workspace.runtime.shutdown()
    body = {
        "name": "分页练习套件",
        "repo_id": "repo_practice",
        "cases": [
            {"case_id": "case-b", "task_id": "task_pending", "truth_ref": "secret_pending_ref", "source_type": "seeded"},
            {"case_id": "case-a", "task_id": "task_practice", "truth_ref": "secret_page_ref", "source_type": "seeded"},
        ],
    }
    app = app_for(workspace)
    try:
        async with app.router.lifespan_context(app):
            transport = ASGITransport(app=app, raise_app_exceptions=False)
            async with AsyncClient(transport=transport, base_url="http://localhost", headers={"Origin":"http://localhost"}) as client:
                from tests.runner.support import sign_in
                await sign_in(client)
                headers = {"Idempotency-Key": "suite-freeze-0001"}
                created = await client.post("/api/v1/suites", json=body, headers=headers)
                assert created.status_code == 201
                receipt = created.json()["data"]
                assert receipt["case_count"] == 2 and len(receipt["manifest_hash"]) == 64
                suite_id = receipt["suite_id"]

                replay = await client.post("/api/v1/suites", json=body, headers=headers)
                assert replay.status_code == 201 and replay.json()["data"] == receipt
                duplicate = await client.post(
                    "/api/v1/suites", json=body, headers={"Idempotency-Key": "suite-freeze-other"},
                )
                assert duplicate.status_code == 409 and duplicate.json()["error"]["code"] == "SUITE_CONFLICT"
                reused = await client.post(
                    "/api/v1/suites", json={**body, "name": "另一个名称"}, headers=headers,
                )
                assert reused.status_code == 409 and reused.json()["error"]["code"] == "KEY_REUSED"
                invalid_task = {**body, "cases": [
                    {"case_id": "case-x", "task_id": "task_unknown", "truth_ref": "truth_x", "source_type": "historical"},
                ]}
                missing = await client.post(
                    "/api/v1/suites", json=invalid_task, headers={"Idempotency-Key": "suite-invalid-0001"},
                )
                assert missing.status_code == 409 and missing.json()["error"]["code"] == "SUITE_CONFLICT"

                exported = await client.get(f"/api/v1/reports/{suite_id}?format=json")
                assert exported.status_code == 200
                assert exported.headers["X-Request-Id"] == exported.json()["request_id"]
                report = exported.json()["data"]
                assert (report["total_cases"], report["completed"]) == (2, 1)
                assert (report["passed"], report["total"]) == (3, 3)
                cases = {item["task_id"]: item for item in report["cases"]}
                assert [item["task_id"] for item in report["cases"]] == ["task_pending", "task_practice"]
                assert cases["task_pending"]["status"] == "pending"
                assert cases["task_pending"]["revision"] == workspace.revision
                assert cases["task_practice"]["status"] == "finished"
                assert cases["task_practice"]["evidence"] == [f"runs/{run_id}/junit.xml", f"runs/{run_id}/pytest.log"]
                assert "secret_page_ref" not in exported.text and "secret_pending_ref" not in exported.text
                metrics = report["metrics"]
                assert metrics["local_test_pass_rate"] == {
                    "numerator": 3, "denominator": 3, "reason": None, "value": 1.0,
                }
                assert metrics["impact_rollback_coverage"]["numerator"] == 1
                assert metrics["impact_rollback_coverage"]["denominator"] == 1
                assert metrics["impact_rollback_coverage"]["value"] == 1.0
                assert metrics["mean_resolution_time_ms"]["denominator"] == 1
                assert metrics["mean_resolution_time_ms"]["value"] >= 0
                assert metrics["symbol_reference_accuracy"]["value"] is None
                assert metrics["symbol_reference_accuracy"]["denominator"] == 0
                assert metrics["symbol_reference_accuracy"]["reason"]
                assert any("task_pending" in item and "尚未产生" in item for item in report["exceptions"])

                markdown = await client.get(f"/api/v1/reports/{suite_id}?format=md")
                assert markdown.status_code == 200
                assert markdown.headers["content-type"].startswith("text/markdown")
                assert "utf-8" in markdown.headers["content-type"].lower()
                assert markdown.headers["content-disposition"] == f'attachment; filename="{suite_id}.md"'
                text = markdown.content.decode("utf-8")
                assert f"# 评测报告：{suite_id}" in text
                assert "| local_test_pass_rate | 3 | 3 | 1.000000 |" in text
                assert f"| task_practice | finished | {workspace.revision} |" in text
                assert "| task_pending | pending |" in text
                assert "secret_page_ref" not in text and "secret_pending_ref" not in text
                again = await client.get(f"/api/v1/reports/{suite_id}?format=md")
                assert again.content == markdown.content

                unknown = await client.get("/api/v1/reports/suite_unknown?format=json")
                assert unknown.status_code == 404 and unknown.json()["error"]["code"] == "SUITE_UNKNOWN"
    finally:
        workspace.runtime.shutdown()


async def test_empty_denominators_are_null_with_explanations(tmp_path):
    """只有待处理任务时所有不可计算指标返回 null 和明确原因，不伪造 0。"""
    workspace = make_practice(tmp_path, prepare=False)
    app = app_for(workspace)
    body = {
        "name": "空分母练习",
        "repo_id": "repo_practice",
        "cases": [{"case_id": "pending", "task_id": "task_practice", "truth_ref": "truth", "source_type": "seeded"}],
    }
    try:
        async with app.router.lifespan_context(app):
            transport = ASGITransport(app=app, raise_app_exceptions=False)
            async with AsyncClient(transport=transport, base_url="http://localhost", headers={"Origin":"http://localhost"}) as client:
                from tests.runner.support import sign_in
                await sign_in(client)
                created = await client.post(
                    "/api/v1/suites", json=body, headers={"Idempotency-Key": "suite-zero-0001"},
                )
                assert created.status_code == 201
                suite_id = created.json()["data"]["suite_id"]
                report = (await client.get(f"/api/v1/reports/{suite_id}?format=json")).json()["data"]
                assert report["completed"] == 0 and (report["passed"], report["total"]) == (0, 0)
                assert all(metric["value"] is None and metric["reason"] for metric in report["metrics"].values())
                assert report["metrics"]["local_test_pass_rate"]["denominator"] == 0
                assert report["metrics"]["impact_rollback_coverage"]["denominator"] == 0
                text = (await client.get(f"/api/v1/reports/{suite_id}?format=md")).text
                assert "不可计算" in text
                assert "| local_test_pass_rate | 0 | 0 | 不可计算 |" in text
    finally:
        workspace.runtime.shutdown()


def test_report_keeps_last_finished_run_when_later_run_is_interrupted(tmp_path):
    """同一轮先完整通过、后一次运行中断：报告仍取最后一次完整记录并单列后续中断。"""
    workspace = make_practice(tmp_path, prepare=True)
    run_id = finish_correct_run(workspace)
    workspace.runtime.shutdown()
    with workspace.connect() as db:
        baseline_id = db.execute("SELECT baseline_id FROM tasks WHERE task_id='task_practice'").fetchone()[0]
        with db:
            db.execute(
                "INSERT INTO runs(run_id,index_id,attempt_id,baseline_id,profile,status) VALUES (?,?,?,?,?,?)",
                ("run_late_interrupted", "index_practice", "attempt_practice", baseline_id, "page", "interrupted"),
            )
        receipt = reports.create_suite(
            db,
            CreateSuite(
                name="重复运行口径", repo_id="repo_practice",
                cases=[SuiteCase(
                    case_id="repeat", task_id="task_practice", truth_ref="truth_repeat", source_type="seeded",
                )],
            ),
            "report-repeat-runs-01",
        )
        report = reports.build_report(db, receipt.suite_id)
    assert (report.passed, report.total) == (3, 3)
    assert report.cases[0].status == "finished"
    assert report.cases[0].evidence == [f"runs/{run_id}/junit.xml", f"runs/{run_id}/pytest.log"]
    assert any("忽略后续异常运行 run_late_interrupted(interrupted)" in item for item in report.exceptions)
