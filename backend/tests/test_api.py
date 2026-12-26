"""通过真实的 FastAPI 入口验证联调契约，所有数据库操作都在临时目录内完成。"""

from contextlib import closing
from secrets import token_urlsafe

import pytest
from httpx import ASGITransport, AsyncClient

from app.config import Settings
from app.main import create_app
from app.storage import connect

# 与联调手册中的请求字段一致，测试中不执行补丁。
RUN_PATH = "/api/v1/attempts/a1/runs"
RUN_BODY = {"patch_id": "p1", "profile": "page"}
HEADERS = {"Idempotency-Key": "run-a1-001"}
pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    """仅使用与本机 Uvicorn 一致的 asyncio 运行环境。"""
    return "asyncio"


@pytest.fixture
async def client(tmp_path):
    """启动应用生命周期，禁用测试客户端向外抛出异常以验证实际错误信封。"""
    app = create_app(Settings(db_path=tmp_path / "test.sqlite3", accounts_path=tmp_path / "accounts.json"))

    @app.get("/_test/unexpected")
    def unexpected():
        """此路由仅存在于测试实例，用于确认内部错误信息不会外泄。"""
        raise RuntimeError("private-test-data")

    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app, raise_app_exceptions=False)
        origin = "http://127.0.0.1:8000"
        async with AsyncClient(transport=transport, base_url=origin, headers={"Origin": origin}) as http:
            yield http


async def test_health_reflects_live_schema(client, tmp_path):
    """首次访问确认真实建库，后续结构异常不得继续报告正常。"""
    response = await client.get("/api/v1/health")
    body = response.json()
    assert response.status_code == 200
    assert response.headers["X-Request-Id"] == body["request_id"]
    assert body["data"]["table_count"] == 16
    assert body["data"]["schema_version"] == 1

    # 只移除临时测试库中的触发器，验证服务运行中的异常反馈。
    with closing(connect(tmp_path / "test.sqlite3")) as db, db:
        db.execute("DROP TRIGGER check_run")
    unhealthy = await client.get("/api/v1/health")
    assert unhealthy.status_code == 503
    assert unhealthy.json()["error"]["code"] == "DATABASE_UNAVAILABLE"


async def test_handoff_routes(client):
    """核对业务编号、职责及组员接口声明，匿名调用不得触发执行。"""
    paths = (await client.get("/openapi.json")).json()["paths"]
    operations = {
        route["operationId"]: route
        for methods in paths.values()
        for route in methods.values()
        if route["operationId"].startswith("api_")
    }
    assert set(operations) == {f"api_{number:02d}" for number in range(1, 16)}
    assert {key for key, op in operations.items() if op["x-owner"] == "runner"} == {
        "api_07", "api_08", "api_10", "api_15",
    }
    assert "202" in operations["api_07"]["responses"]
    # 文档里必须能看到真实调用所需的两个请求头，避免把鉴权失败误判为参数错误。
    for code in ("api_01", "api_02", "api_03"):
        headers = {p["name"] for p in operations[code]["parameters"] if p["in"] == "header" and p["required"]}
        assert {"X-CSRF-Token", "Idempotency-Key"} <= headers
    assert operations["api_01"]["x-stage"] == operations["api_11"]["x-stage"] == "active"
    assert operations["api_02"]["x-stage"] == operations["api_12"]["x-stage"] == "active"
    assert "text/markdown" in operations["api_10"]["responses"]["200"]["content"]

    # 请求字段合法，当前阶段只验证路由是否可达。
    response = await client.post(RUN_PATH, json=RUN_BODY, headers=HEADERS)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "LOGIN_REQUIRED"


async def test_validation_rejects_unsafe_input(client):
    """检查写操作的请求键、未知字段、路径约束和格式错误。"""
    repository = {"root_key": "course", "relative_path": "../outside", "ref": "main"}
    # 匿名请求应先被身份校验拒绝；登录之后再独立验证原有的路径格式约束。
    anonymous = await client.post("/api/v1/repositories", json=repository, headers=HEADERS)
    assert anonymous.status_code == 401
    login = await client.post("/api/v1/sessions/setup", json={"username": "owner", "password": token_urlsafe(18)})
    auth = {**HEADERS, "X-CSRF-Token": login.json()["data"]["csrf_token"]}
    client.headers.update({"X-CSRF-Token": auth["X-CSRF-Token"]})
    missing = await client.post(RUN_PATH, json=RUN_BODY)
    assert missing.status_code == 422
    assert missing.json()["error"]["field"].lower() == "idempotency-key"
    extra = await client.post(RUN_PATH, headers=HEADERS, json={**RUN_BODY, "command": "private-test-data"})
    assert extra.status_code == 422
    assert "private-test-data" not in extra.text
    invalid = await client.post("/api/v1/repositories", json=repository, headers=auth)
    assert invalid.status_code == 422
    assert invalid.json()["error"]["field"] == "relative_path"
    malformed = await client.post(RUN_PATH, headers={**HEADERS, "Content-Type": "application/json"}, content="{")
    assert malformed.status_code == 400


async def test_publish_requires_boolean_confirmation(client):
    """对同一请求只更换确认值，只有 JSON 布尔值 true 可以进入资源检查。"""
    from tests.runner.support import sign_in
    await sign_in(client)
    url = "/api/v1/attempts/a1/pull-requests"
    approval = {
        "patch_id": "p1", "target": "review", "run_id": "u1",
        "version": 1, "base_revision": "a" * 40,
    }
    for value in (1, "true", False, None, True):
        response = await client.post(url, headers=HEADERS, json={**approval, "confirmed": value})
        assert response.status_code == (404 if value is True else 422)


@pytest.mark.parametrize(("url", "status", "code"), [
    ("/api/v1/reports/suite1?format=pdf", 422, "FORMAT_INVALID"),
    ("/api/v1/unknown", 404, "NOT_FOUND"),
    ("/_test/unexpected", 500, "INTERNAL_ERROR"),
])
async def test_uniform_error_envelope(client, url, status, code):
    """业务、路由和服务器异常都要提供相同的追踪编号与错误结构。"""
    from tests.runner.support import sign_in
    await sign_in(client)
    response = await client.get(url)
    assert response.status_code == status
    assert response.json()["request_id"] == response.headers["X-Request-Id"]
    assert response.json()["error"]["code"] == code
    assert "private-test-data" not in response.text
