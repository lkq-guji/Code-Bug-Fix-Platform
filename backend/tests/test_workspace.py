"""第二阶段端到端测试，使用隔离的账号、SQLite 和临时真实 Git 提交。"""

import asyncio
import json
import os
import subprocess
from contextlib import closing
from pathlib import Path
from secrets import token_urlsafe

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr

from app.accounts import Credentials, add_account
from app.api.sessions import COOKIE, IDLE_SECONDS
from app.config import Settings, default_profiles
from app.indexing.python_tree import decode_source, structure
from app.main import create_app
from app.runner.contracts import Snapshot
from app.storage import connect

pytestmark = pytest.mark.anyio
ORIGIN = "http://127.0.0.1:5173"
BASE = "/api/v1"
REGISTER = {"root_key": "course", "relative_path": "示例 项目", "ref": "main"}
MODULE = {"module": "app/services", "profile": "page"}
SOURCE = "app/services/page.py"
TEXT = (
    "# 已提交的分页逻辑\r\n"
    "from math import floor\r\n"
    "class Pager:\r\n"
    "    @staticmethod\r\n"
    "    def offset(page, size):\r\n"
    "        return 0\r\n"
)


@pytest.fixture
def anyio_backend():
    """与本机 Uvicorn 使用相同的异步后端。"""
    return "asyncio"


def git(folder: Path, *args: str, data: bytes = b"") -> str:
    """固定临时提交作者和配置，不读取用户的签名与钩子设置。"""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    result = subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", *args],
        cwd=folder, env=env, check=True, input=data, capture_output=True, timeout=10,
    )
    return result.stdout.decode("utf-8").strip()


@pytest.fixture
def repo(tmp_path):
    """准备中文与空格路径、可解析源码、错误源码、应只读和排除的文件。"""
    root = tmp_path / "仓库 根" / REGISTER["relative_path"]
    root.mkdir(parents=True)
    git(root, "init", "-b", "main")
    git(root, "config", "core.autocrlf", "false")
    files = {
        SOURCE: TEXT.encode(),
        "app/services/bad.py": b"def broken(:\n    pass\n",
        "app/services/config.py": b"MODE = 1\n",
        "app/services/.env": b"hidden-value",
        "app/services/secret_key.py": b"hidden-value",
        "app/services/binary.py": b"\0\1",
        "app/services/build/generated.py": b"ignored",
        "app/services_extra/other.py": b"unrelated",
        "tests/test_page.py": b"def test_page():\n    assert True\n",
        "pyproject.toml": b"[tool.pytest.ini_options]\n",
    }
    for name, blob in files.items():
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(blob)
    git(root, "add", "-f", ".")
    git(root, "commit", "-m", "准备分页模块")
    return root


@pytest.fixture
def config(tmp_path):
    """两个授权根分别模拟组长与另一个仓库的访问边界。"""
    return Settings(
        db_path=tmp_path / "test.sqlite3", accounts_path=tmp_path / "people.json",
        roots={"course": tmp_path / "仓库 根", "another": tmp_path / "其他"}, profiles=default_profiles(),
    )


@pytest.fixture
async def client(config):
    """首位维护者在临时目录内建号。其口令不写进仓库或日志。"""
    app = create_app(config)
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url=ORIGIN, headers={"Origin": ORIGIN}) as http:
            login = await http.post(BASE + "/sessions/setup", json={"username": "owner", "password": token_urlsafe()})
            assert login.status_code == 200
            http.headers["X-CSRF-Token"] = login.json()["data"]["csrf_token"]
            http.headers["Idempotency-Key"] = "demo-request-01"
            yield http


async def registered(client):
    """真实调用 API-01 和 API-02，返回用于后续断言的资源编号。"""
    response = await client.post(BASE + "/repositories", json=REGISTER)
    assert response.status_code == 201, response.text
    record = response.json()["data"]
    accepted = await client.post(f"{BASE}/repositories/{record['repo_id']}/indexes", json=MODULE)
    assert accepted.status_code == 202, accepted.text
    return record, accepted.json()["data"]["index_id"]


async def test_session_and_expiry(config):
    """核对首次配置、Cookie 属性、跨站请求、防伪令牌和 30 分钟失效边界。"""
    app = create_app(config)
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url=ORIGIN, headers={"Origin": ORIGIN}) as http:
            credentials = {"username": "owner", "password": token_urlsafe()}
            state = (await http.get(BASE + "/sessions/setup")).json()["data"]
            assert state == {"needs_setup": True, "signed_in": False}
            missing_origin = await http.post(BASE + "/sessions/setup", json=credentials, headers={"Origin": ""})
            assert missing_origin.status_code == 403 and not config.accounts_path.exists()
            setup = await http.post(BASE + "/sessions/setup", json=credentials)
            assert setup.status_code == 200
            cookie = setup.headers["set-cookie"].lower()
            assert "httponly" in cookie and "samesite=strict" in cookie
            assert credentials["password"] not in config.accounts_path.read_text()
            state = (await http.get(BASE + "/sessions/setup")).json()["data"]
            assert state == {"needs_setup": False, "signed_in": True}
            assert (await http.post(BASE + "/sessions/setup", json=credentials)).status_code == 409
            assert (await http.get(BASE + "/sessions/current")).status_code == 200
            denied = await http.post(BASE + "/sessions", json=credentials, headers={"Origin": "https://example.invalid"})
            assert denied.status_code == 403
            assert (await http.delete(BASE + "/sessions/current")).status_code == 403
            previous = http.cookies[COOKIE]
            csrf = setup.json()["data"]["csrf_token"]
            logout = await http.delete(BASE + "/sessions/current", headers={"X-CSRF-Token": csrf})
            assert logout.status_code == 204 and COOKIE not in http.cookies
            assert previous not in app.state.sessions.logins
            assert (await http.get(BASE + "/workspace")).status_code == 401
            login = await http.post(BASE + "/sessions", json=credentials)
            assert login.status_code == 200 and http.cookies[COOKIE] != previous
            app.state.sessions.logins[http.cookies[COOKIE]].touched -= IDLE_SECONDS
            assert not (await http.get(BASE + "/sessions/setup")).json()["data"]["signed_in"]
            assert (await http.get(BASE + "/workspace")).status_code == 401


async def test_missing_committed_tests_allows_location_only(repo, client):
    """本机有文件但固定提交缺少测试，不能让用户进入空的测试运行。"""
    git(repo, "rm", "--cached", "tests/test_page.py")
    git(repo, "commit", "-m", "模拟只提交了源码")
    record, index_id = await registered(client)
    assert record["test_count"] == 0 and record["test_entries"] == {}
    url = f"{BASE}/indexes/{index_id}"
    preview = (await client.get(url + "/preview")).json()["data"]
    assert "未找到 pytest 测试文件" in preview["scope"]["test_problem"]
    response = await client.post(url + "/prepare", json={})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "TEST_ENTRY_UNAVAILABLE"
    assert (await client.get(url)).json()["data"]["status"] == "queued"


async def test_preview_uses_only_frozen_commit(repo, client, config):
    """工作区修改、未跟踪文件和后续提交均不能改变原预览。"""
    before = git(repo, "rev-parse", "HEAD")
    (repo / SOURCE).write_text("# 未提交的修改", encoding="utf-8")
    (repo / "app/services/new.py").write_text("not_in_snapshot = 1")
    original_status = git(repo, "status", "--porcelain")
    record, index_id = await registered(client)
    assert record["revision"] == before and record["dirty"] and record["branch"] == "main"
    assert record["test_count"] == 1 and record["suggested_profile"] == "page"
    assert git(repo, "status", "--porcelain") == original_status
    url = f"{BASE}/indexes/{index_id}"
    manifest = await client.get(url + "/preview")
    assert manifest.status_code == 200 and "hidden-value" not in manifest.text
    assert "未提交的修改" not in manifest.text and str(repo) not in manifest.text
    data = manifest.json()["data"]
    assert (data["parsed"], data["failed"]) == (1, 1)
    entries = {item["path"]: item for item in data["files"]}
    assert "app/services/new.py" not in entries and "app/services_extra/other.py" not in entries
    assert entries["tests/test_page.py"]["access"] == entries["pyproject.toml"]["access"] == "readonly"
    assert entries["app/services/config.py"]["access"] == "readonly"
    assert entries["app/services/bad.py"]["error"]
    for path in (".env", "secret_key.py", "binary.py", "build/generated.py"):
        assert entries["app/services/" + path]["file_id"] is None
    assert (await client.get(url + "/preview/unknown")).status_code == 404

    # 当前分支向前移动，复用原始请求键仍返回旧的快照标识。
    git(repo, "add", ".")
    git(repo, "commit", "-m", "分支前移")
    repeated = await client.post(BASE + "/repositories", json=REGISTER)
    assert repeated.json()["data"]["repo_id"] == record["repo_id"]
    detail = (await client.get(url + "/preview/" + entries[SOURCE]["file_id"])).json()["data"]
    assert detail["content"] == TEXT
    method = next(symbol for symbol in detail["symbols"] if symbol["name"] == "offset")
    assert (method["qualified_name"], method["kind"]) == ("Pager.offset", "method")
    assert (method["line_start"], method["definition_line"], method["line_end"]) == (4, 5, 6)
    assert any(item["kind"] == "import" for item in detail["symbols"])

    # 新键登记前移后的分支，取得新快照，范围仍取原模块。
    client.headers["Idempotency-Key"] = "demo-request-02"
    current, other_id = await registered(client)
    assert current["repo_id"] != record["repo_id"] and not current["dirty"]
    assert (await client.get(f"{BASE}/indexes/{other_id}/preview/" + entries[SOURCE]["file_id"])).status_code == 404
    with closing(connect(config.db_path)) as db:
        paths = db.execute("SELECT allowed_paths FROM indexes_registry WHERE index_id=?", (index_id,)).fetchone()[0]
        assert SOURCE in paths and "tests/" not in paths and "config.py" not in paths
        assert db.execute("SELECT count(*) FROM symbols").fetchone()[0] == 0


async def test_concurrent_writes_and_unready_index(repo, client, config):
    """多次并发提交只生成一套记录，预览成功不能解锁正式任务与全局查询。"""
    first, second = await asyncio.gather(registered(client), registered(client))
    assert first == second
    record, index_id = first
    url = f"{BASE}/indexes/{index_id}"
    current = (await client.get(url)).json()["data"]
    assert current["status"] == "queued" and current["baseline_id"] is None and current["blocker"]
    symbols = await client.get(url + "/symbols")
    task = await client.post(BASE + "/tasks", json={"issue": "分页重复", "expected": "第二页", "index_id": index_id})
    for result in (task, symbols):
        assert result.status_code == 409 and result.json()["error"]["code"] == "INDEX_PENDING"
    freeze = f"{BASE}/repositories/{record['repo_id']}/indexes"
    changed = await client.post(freeze, json={**MODULE, "module": "app"})
    assert changed.status_code == 409 and changed.json()["error"]["code"] == "KEY_REUSED"
    # 即便换了请求键，相同提交、模块和配置仍然复用同一条记录。
    client.headers["Idempotency-Key"] = "another-request-02"
    assert await registered(client) == first
    with closing(connect(config.db_path)) as db:
        for table in ("repositories", "indexes_registry"):
            assert db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM request_keys").fetchone()[0] == 4


async def test_handoff_rechecks_frozen_paths(repo, client, config):
    """实际清单要能交给执行器读取。检测到范围不一致时，同时阻止预览与导出。"""
    record, index_id = await registered(client)
    url = f"{BASE}/indexes/{index_id}"
    result = await client.get(url + "/handoff")
    assert result.status_code == 200 and result.headers["cache-control"] == "no-store"
    data = result.json()["data"]
    snapshot = Snapshot.model_validate(data["snapshot"])
    assert snapshot.repo_id == record["repo_id"] and snapshot.revision == git(repo, "rev-parse", "HEAD")
    assert snapshot.index_id == index_id and snapshot.scope_id == (await client.get(url)).json()["data"]["scope_id"]
    assert data == {
        "snapshot": snapshot.model_dump(), **MODULE, "allowed_paths": ["app/services/bad.py", SOURCE],
    }
    # 模拟测试库内的旧清单丢失。后台不能静默扩大写权限，也不能导出与预览不同的结果。
    with closing(connect(config.db_path)) as db, db:
        db.execute("UPDATE indexes_registry SET allowed_paths=? WHERE index_id=?", (json.dumps([SOURCE]), index_id))
    for operation in ("/handoff", "/preview"):
        blocked = await client.get(url + operation)
        assert blocked.status_code == 409 and blocked.json()["error"]["code"] == "SCOPE_CHANGED"


async def test_restart_restores_snapshot_but_not_session(repo, client, config):
    """用同一份 SQLite 和账户文件新建进程内应用，旧 Cookie 失效，重新登录后可查看原快照。"""
    original, index_id = await registered(client)
    password = token_urlsafe()
    add_account(config, Credentials(username="reader", password=SecretStr(password)), "evaluator", ["course"])
    app = create_app(config)
    async with app.router.lifespan_context(app):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url=ORIGIN, cookies=client.cookies, headers={"Origin": ORIGIN},
        ) as fresh:
            url = f"{BASE}/indexes/{index_id}"
            assert (await fresh.get(url + "/preview")).status_code == 401
            assert (await fresh.get(url + "/handoff")).status_code == 401
            login = await fresh.post(BASE + "/sessions", json={"username": "reader", "password": password})
            assert login.status_code == 200
            manifest = (await fresh.get(url + "/handoff")).json()["data"]
            assert manifest["snapshot"]["revision"] == original["revision"]
            # 配置名相同、测试入口已改变时，必须重新冻结，不能复用旧许可清单。
            config.profiles["page"].entry = "tests/another.py"
            changed = await fresh.get(url + "/handoff")
            assert changed.status_code == 409 and changed.json()["error"]["code"] == "SCOPE_CHANGED"


async def test_reject_external_missing_and_empty(repo, client):
    """拒绝无效授权、非 Git 目录、空仓库、无效引用、空模块和未配置测试。"""
    empty = repo.parent / "empty"
    empty.mkdir()
    git(empty, "init", "-b", "main")
    for change, code in [
        ({"root_key": "unknown"}, "ROOT_DENIED"),
        ({"relative_path": "empty"}, "REF_UNKNOWN"),
        ({"relative_path": "missing"}, "REPOSITORY_UNAVAILABLE"),
        ({"ref": "HEAD~1"}, "REF_UNKNOWN"),
    ]:
        response = await client.post(BASE + "/repositories", json={**REGISTER, **change})
        assert response.json()["error"]["code"] == code
    record, _ = await registered(client)
    url = f"{BASE}/repositories/{record['repo_id']}/indexes"
    for i, (change, code) in enumerate([
        ({"module": "tests"}, "EMPTY_SCOPE"), ({"module": "does-not-exist"}, "EMPTY_SCOPE"),
        ({"profile": "unregistered"}, "PROFILE_UNKNOWN"),
    ]):
        response = await client.post(url, json={**MODULE, **change}, headers={"Idempotency-Key": f"new-scope-{i}"})
        assert response.status_code == 422 and response.json()["error"]["code"] == code


async def test_readonly_and_cross_root(repo, client, config):
    """评测员可查看已授权的记录，跨根读取和发起登记分别返回 404、403。"""
    record, index_id = await registered(client)
    for key, status in [("course", 200), ("another", 404)]:
        password = token_urlsafe()
        add_account(config, Credentials(username=key, password=SecretStr(password)), "evaluator", [key])
        session = await client.post(BASE + "/sessions", json={"username": key, "password": password})
        client.headers["X-CSRF-Token"] = session.json()["data"]["csrf_token"]
        assert (await client.post(BASE + "/repositories", json=REGISTER)).status_code == 403
        assert (await client.get(f"{BASE}/repositories/{record['repo_id']}")).status_code == status
        assert (await client.get(f"{BASE}/indexes/{index_id}/preview")).status_code == status
        assert (await client.get(f"{BASE}/indexes/{index_id}/handoff")).status_code == status
        analysis = await client.post(f"{BASE}/indexes/{index_id}/analysis", json={"query": "Pager"})
        assert analysis.status_code == status
        if status == 200:
            assert analysis.json()["data"]["total"] == 2
            assert "test_page" not in analysis.text
        else:
            assert "Pager" not in analysis.text
        visible = (await client.get(BASE + "/workspace")).json()["data"]
        assert len(visible["repositories"]) == (1 if status == 200 else 0)


async def test_git_symlink_is_not_followed(repo, client):
    """用 Git 直接记录链接对象，无需 Windows 创建系统符号链接的权限。"""
    oid = git(repo, "hash-object", "-w", "--stdin", data=b"../../../outside.py")
    git(repo, "update-index", "--add", "--cacheinfo", f"120000,{oid},app/services/link.py")
    git(repo, "commit", "-m", "增加链接条目")
    result = (await client.post(BASE + "/repositories", json=REGISTER)).json()["data"]
    blocked = await client.post(f"{BASE}/repositories/{result['repo_id']}/indexes", json=MODULE)
    assert blocked.status_code == 422 and blocked.json()["error"]["code"] == "LINK_IN_SCOPE"


def test_encoding_line_numbers_and_nested_functions():
    """中文编码声明、同名方法和嵌套定义都要能直接定位到原始行。"""
    source = "# coding: gbk\n# 页码换算\nclass A:\n    def f(self):\n        def f(): pass\nclass B:\n    async def f(self): pass\n"
    decoded = decode_source(source.encode("gbk"), python=True)
    assert decoded and decoded[0] == source
    symbols, error = structure(decoded[0])
    assert not error
    assert [(item.qualified_name, item.definition_line) for item in symbols if item.name == "f"] == [
        ("A.f", 4), ("A.f.f", 5), ("B.f", 7),
    ]


@pytest.mark.parametrize("newline", ["\n", "\r\n", "\r"])
def test_line_endings_and_unrepresentable_text(newline):
    """三种换行下的定义位置应相同，无法送入语法树的编码仅排除对应文件。"""
    source = newline.join(["# 示例", "class Pager:", "    def offset(self):", "        return 0", ""])
    decoded = decode_source(source.encode(), python=True)
    assert decoded and decoded[0] == source
    symbols, error = structure(decoded[0])
    assert not error and [(s.qualified_name, s.definition_line) for s in symbols] == [
        ("Pager", 2), ("Pager.offset", 3),
    ]
    assert decode_source(b"# coding: unicode_escape\n#\\uD800\n", python=True) is None
    assert decode_source(b"# coding: unicode_escape\n#\\x00\n", python=True) is None


async def test_plain_folder_first_commit(repo, client):
    folder = repo.parent / "新项目"
    folder.mkdir()
    for name, text in {
        "main.py": "def add(x): return x + 1\n", "test_main.py": "def test_add(): pass\n",
        "sub/helper.py": "def extra(): pass\n", ".gitignore": "ignored.py\n",
        "ignored.py": "ignored = 1", ".env": "ignored", "cache.pyc": "ignored",
        "auth.py": "API_KEY='sample-value'", "credentials.py": "data=1",
        "venv/lib.py": "class V: pass", "private/data.txt": "no",
    }.items():
        path = folder/name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(text.encode())
    assert (await client.get(BASE+"/workspace")).is_success
    assert not (folder/".git").exists()
    body = dict(root_key="course", relative_path=folder.name, ref="HEAD")
    response = await client.post(BASE+"/repositories",json=body)
    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert git(folder,"remote") == ""
    assert set(git(folder,"ls-files").splitlines()) == {".gitignore","main.py","sub/helper.py","test_main.py"}
    assert git(folder,"rev-parse","HEAD") == data["revision"]
    base = BASE+"/repositories/"+data["repo_id"]
    hit = (await client.post(base+"/discover",json=dict(mode="locate",query="add"))).json()["data"]["matches"][0]
    assert hit["module"] == "." and hit["path"] == "main.py"
    result = await client.post(base+"/indexes",json=dict(module=".",profile="page"))
    assert result.status_code == 202, result.text
    assert git(folder,"rev-list","--count","HEAD") == "1"
    (folder/"main.py").write_bytes(b"changed = True\n")
    response = await client.post(BASE+"/repositories",json=body,headers={"Idempotency-Key":"repeat-project"})
    assert response.json()["data"]["revision"] == data["revision"]
    assert (folder/"main.py").read_bytes() == b"changed = True\n"


async def test_no_init_on_bad_project(repo, client):
    for path, ref in [("no-code","HEAD"),("bad-version","other"),(repo.name+"/nested","HEAD")]:
        folder = repo.parent/path
        folder.mkdir()
        (folder/"main.py").write_bytes(b"password = 'test-only'" if path=="no-code" else b"x=1")
        body = dict(root_key="course", relative_path=path, ref=ref)
        response = await client.post(BASE+"/repositories", json=body)
        assert response.status_code == 422, response.text
        assert not (folder/".git").exists()
