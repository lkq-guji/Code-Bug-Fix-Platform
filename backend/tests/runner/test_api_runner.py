"""通过现有 FastAPI 入口验证 API-07/08 的后台执行、去重、阻断与重启恢复。"""

from __future__ import annotations

import asyncio
import json
from hashlib import sha256

import pytest
from httpx import ASGITransport, AsyncClient

from app.config import Settings
from app.main import create_app
from app.runner.repository import artifact_path, persist_validation
from app.runner.validation import validate_patch
from tests.runner.support import CORRECT_DIFF, make_practice

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


def app_for(workspace):
    """同一真实应用工厂注入练习数据库与受信执行配置。"""
    settings = Settings(
        db_path=workspace.db_path, runner_data_dir=workspace.data_dir,
        roots=workspace.runtime.config.roots, accounts_path=workspace.data_dir / "accounts.json",
        runner_config=workspace.data_dir / "unused.json",
    )
    return create_app(settings, runner=workspace.runtime)


def prepare_correct_artifact(workspace) -> str:
    """人工核对补丁经静态校验后登记为轮次制品。"""
    with workspace.connect() as db:
        validation = validate_patch(
            workspace.snapshot, ["app/services/page.py"], workspace.target, CORRECT_DIFF,
            runtime=workspace.runtime, db=db,
        )
        assert validation.passed is True
        return persist_validation(db, workspace.runtime, "attempt_practice", validation, CORRECT_DIFF)


async def wait_terminal(client: AsyncClient, run_id: str) -> dict:
    """测试轮询与页面一致：只在 queued/running 时继续，终态立即停止。"""
    deadline = asyncio.get_running_loop().time() + 15
    while asyncio.get_running_loop().time() < deadline:
        response = await client.get(f"/api/v1/runs/{run_id}")
        assert response.status_code == 200
        payload = response.json()
        if payload["data"]["status"] not in {"queued", "running"}:
            return payload["data"]
        await asyncio.sleep(0.03)
    raise AssertionError("运行未在测试时限内进入终态")


async def test_api_07_202_background_result_and_retry(tmp_path):
    """API-07 立即返回 202 queued；API-08 查到三项全通过，同键重试返回同一运行。"""
    workspace = make_practice(tmp_path, prepare=True)
    before = workspace.status()
    patch_id = prepare_correct_artifact(workspace)
    app = app_for(workspace)
    headers = {"Idempotency-Key": "api07-correct-001"}
    body = {"patch_id": patch_id, "profile": "page"}
    try:
        async with app.router.lifespan_context(app):
            transport = ASGITransport(app=app, raise_app_exceptions=False)
            async with AsyncClient(transport=transport, base_url="http://localhost", headers={"Origin":"http://localhost"}) as client:
                from tests.runner.support import sign_in
                await sign_in(client)
                started = await client.post("/api/v1/attempts/attempt_practice/runs", json=body, headers=headers)
                assert started.status_code == 202
                receipt = started.json()
                assert receipt["request_id"] == started.headers["X-Request-Id"]
                assert receipt["data"]["status"] == "queued"
                run_id = receipt["data"]["run_id"]

                detail = await wait_terminal(client, run_id)
                assert detail["status"] == "finished"
                assert (detail["passed"], detail["total"]) == (3, 3)
                assert [node["after"] for node in detail["nodes"]] == ["passed", "passed", "passed"]
                assert detail["blockers"] == []

                retried = await client.post("/api/v1/attempts/attempt_practice/runs", json=body, headers=headers)
                assert retried.status_code == 202
                assert retried.json()["data"]["run_id"] == run_id
                assert retried.json()["data"]["status"] == "finished"
    finally:
        workspace.runtime.shutdown()
    assert workspace.status() == before
    assert list(workspace.runtime.worktree_root.iterdir()) == []


async def test_key_conflict_blocked_patch_and_unknown_ids(tmp_path):
    """同键改载荷返回 KEY_REUSED，未校验/未知轮次与未知运行返回稳定错误码。"""
    workspace = make_practice(tmp_path, prepare=True)
    app = app_for(workspace)
    try:
        async with app.router.lifespan_context(app):
            transport = ASGITransport(app=app, raise_app_exceptions=False)
            async with AsyncClient(transport=transport, base_url="http://localhost", headers={"Origin":"http://localhost"}) as client:
                from tests.runner.support import sign_in
                await sign_in(client)
                unvalidated = await client.post(
                    "/api/v1/attempts/attempt_practice/runs",
                    json={"patch_id": "not_validated", "profile": "page"},
                    headers={"Idempotency-Key": "api07-blocked-001"},
                )
                assert unvalidated.status_code == 409
                assert unvalidated.json()["error"]["code"] == "PATCH_BLOCKED"

                unknown_attempt = await client.post(
                    "/api/v1/attempts/no_such_attempt/runs",
                    json={"patch_id": "p1", "profile": "page"},
                    headers={"Idempotency-Key": "api07-unknown-001"},
                )
                assert unknown_attempt.status_code == 404
                assert unknown_attempt.json()["error"]["code"] == "ATTEMPT_UNKNOWN"

                patch_id = prepare_correct_artifact(workspace)
                key = "api07-reuse-0001"
                first = await client.post(
                    "/api/v1/attempts/attempt_practice/runs",
                    json={"patch_id": patch_id, "profile": "page"}, headers={"Idempotency-Key": key},
                )
                assert first.status_code == 202
                await wait_terminal(client, first.json()["data"]["run_id"])
                reused = await client.post(
                    "/api/v1/attempts/attempt_practice/runs",
                    json={"patch_id": "another_patch", "profile": "page"}, headers={"Idempotency-Key": key},
                )
                assert reused.status_code == 409
                assert reused.json()["error"]["code"] == "KEY_REUSED"

                unknown_run = await client.get("/api/v1/runs/run_does_not_exist")
                assert unknown_run.status_code == 404
                assert unknown_run.json()["error"]["code"] == "RUN_UNKNOWN"
    finally:
        workspace.runtime.shutdown()


async def test_tampered_patch_artifact_is_blocked_before_run(tmp_path):
    """落库摘要不变但补丁文件被改写时，执行前重新计算摘要并返回 PATCH_BLOCKED。"""
    workspace = make_practice(tmp_path, prepare=True)
    patch_id = prepare_correct_artifact(workspace)
    with workspace.connect() as db:
        row = db.execute("SELECT relative_path FROM artifacts WHERE artifact_id=?", (patch_id,)).fetchone()
    target = artifact_path(workspace.runtime, row["relative_path"])
    target.write_bytes(target.read_bytes() + b"\n# tampered\n")
    app = app_for(workspace)
    try:
        async with app.router.lifespan_context(app):
            transport = ASGITransport(app=app, raise_app_exceptions=False)
            async with AsyncClient(transport=transport, base_url="http://localhost", headers={"Origin":"http://localhost"}) as client:
                from tests.runner.support import sign_in
                await sign_in(client)
                response = await client.post(
                    "/api/v1/attempts/attempt_practice/runs",
                    json={"patch_id": patch_id, "profile": "page"},
                    headers={"Idempotency-Key": "api07-tampered-1"},
                )
                assert response.status_code == 409
                assert response.json()["error"]["code"] == "PATCH_BLOCKED"
    finally:
        workspace.runtime.shutdown()
    with workspace.connect() as db:
        assert db.execute("SELECT count(*) FROM runs WHERE attempt_id IS NOT NULL").fetchone()[0] == 0


async def test_out_of_scope_artifact_is_revalidated_and_never_starts_tests(tmp_path):
    """即使库里伪造了全通过 checks 并同步改写文件摘要，执行前复核越界仍阻断且零运行。"""
    workspace = make_practice(tmp_path, prepare=True)
    patch_id = prepare_correct_artifact(workspace)
    outside_diff = """--- a/app/services/page.py
+++ b/app/services/page.py
@@ -1,2 +1,3 @@
+DEBUG = True
 def offset(page, size):
     return 0
"""
    raw = outside_diff.encode("utf-8")
    with workspace.connect() as db:
        row = db.execute("SELECT relative_path FROM artifacts WHERE artifact_id=?", (patch_id,)).fetchone()
        target = artifact_path(workspace.runtime, row["relative_path"])
        target.write_bytes(raw)
        with db:
            db.execute("UPDATE artifacts SET sha256=? WHERE artifact_id=?", (sha256(raw).hexdigest(), patch_id))
    app = app_for(workspace)
    try:
        async with app.router.lifespan_context(app):
            transport = ASGITransport(app=app, raise_app_exceptions=False)
            async with AsyncClient(transport=transport, base_url="http://localhost", headers={"Origin":"http://localhost"}) as client:
                from tests.runner.support import sign_in
                await sign_in(client)
                response = await client.post(
                    "/api/v1/attempts/attempt_practice/runs",
                    json={"patch_id": patch_id, "profile": "page"},
                    headers={"Idempotency-Key": "api07-outside-01"},
                )
                assert response.status_code == 409
                assert response.json()["error"]["code"] == "PATCH_BLOCKED"
    finally:
        workspace.runtime.shutdown()
    with workspace.connect() as db:
        assert db.execute("SELECT count(*) FROM runs WHERE attempt_id IS NOT NULL").fetchone()[0] == 0
    assert not workspace.runtime.worktree_root.exists() or list(workspace.runtime.worktree_root.iterdir()) == []


async def test_concurrent_different_keys_reuse_one_active_run(tmp_path):
    """同一轮次两个新请求键并发到达，只产生一个运行编号和执行记录。"""
    workspace = make_practice(tmp_path, prepare=True)
    patch_id = prepare_correct_artifact(workspace)
    app = app_for(workspace)
    try:
        async with app.router.lifespan_context(app):
            transport = ASGITransport(app=app, raise_app_exceptions=False)
            async with AsyncClient(transport=transport, base_url="http://localhost", headers={"Origin":"http://localhost"}) as client:
                from tests.runner.support import sign_in
                await sign_in(client)
                url = "/api/v1/attempts/attempt_practice/runs"
                body = {"patch_id": patch_id, "profile": "page"}
                one, two = await asyncio.gather(
                    client.post(url, json=body, headers={"Idempotency-Key": "api07-concurrent-a"}),
                    client.post(url, json=body, headers={"Idempotency-Key": "api07-concurrent-b"}),
                )
                assert one.status_code == two.status_code == 202
                assert one.json()["data"]["run_id"] == two.json()["data"]["run_id"]
                await wait_terminal(client, one.json()["data"]["run_id"])
    finally:
        workspace.runtime.shutdown()
    with workspace.connect() as db:
        assert db.execute("SELECT count(*) FROM runs WHERE attempt_id IS NOT NULL").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM request_keys WHERE action LIKE 'api_07:%'").fetchone()[0] == 2


async def test_results_persist_across_restart_and_stale_run_recovers_interrupted(tmp_path):
    """正常结果重启后可读；上次进程遗留 running 在下次启动标为 interrupted 并补 missing。"""
    workspace = make_practice(tmp_path, prepare=True)
    patch_id = prepare_correct_artifact(workspace)
    app = app_for(workspace)
    run_id = ""
    try:
        async with app.router.lifespan_context(app):
            transport = ASGITransport(app=app, raise_app_exceptions=False)
            async with AsyncClient(transport=transport, base_url="http://localhost", headers={"Origin":"http://localhost"}) as client:
                from tests.runner.support import sign_in
                await sign_in(client)
                started = await client.post(
                    "/api/v1/attempts/attempt_practice/runs",
                    json={"patch_id": patch_id, "profile": "page"},
                    headers={"Idempotency-Key": "api07-restart-01"},
                )
                run_id = started.json()["data"]["run_id"]
                first = await wait_terminal(client, run_id)
    finally:
        workspace.runtime.shutdown()

    # 模拟另一个进程在测试中途彻底退出，只留下 running 行。
    with workspace.connect() as db, db:
        baseline_id = db.execute("SELECT baseline_id FROM tasks WHERE task_id='task_practice'").fetchone()[0]
        db.execute(
            "INSERT INTO runs(run_id,index_id,attempt_id,baseline_id,profile,status) VALUES (?,?,?,?,?,?)",
            ("run_stale_after_crash", "index_practice", "attempt_practice", baseline_id, "page", "running"),
        )
    restarted = app_for(workspace)
    try:
        async with restarted.router.lifespan_context(restarted):
            transport = ASGITransport(app=restarted, raise_app_exceptions=False)
            async with AsyncClient(transport=transport, base_url="http://localhost", headers={"Origin":"http://localhost"}) as client:
                from tests.runner.support import sign_in
                await sign_in(client)
                persisted = await client.get(f"/api/v1/runs/{run_id}")
                assert persisted.status_code == 200
                assert persisted.json()["data"] == first
                interrupted = await client.get("/api/v1/runs/run_stale_after_crash")
                assert interrupted.status_code == 200
                body = interrupted.json()["data"]
                assert body["status"] == "interrupted"
                assert body["passed"] == 0 and body["total"] == 3
                assert [node["after"] for node in body["nodes"]] == ["missing", "missing", "missing"]
                assert "RUN_INTERRUPTED" in body["blockers"]
    finally:
        workspace.runtime.shutdown()
