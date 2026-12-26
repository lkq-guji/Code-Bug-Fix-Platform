"""练习仓库工厂：所有 Git 仓库、数据库和制品均位于 pytest 临时目录。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from app.runner.contracts import Snapshot, TargetSymbol
from app.runner.pytest_runner import prepare_baseline
from app.runner.runtime import RunnerConfig, RunnerProfile, RunnerRuntime
from app.storage import connect, initialize_database

PAGE_PATH = "app/services/page.py"
PAGE_SOURCE = "def offset(page, size):\n    return 0\n"
PAGE_TESTS = """from app.services.page import offset


def test_first_page():
    assert offset(1, 10) == 0


def test_second_page():
    assert offset(2, 10) == 10


def test_third_page():
    assert offset(3, 5) == 10
"""
CORRECT_DIFF = """--- a/app/services/page.py
+++ b/app/services/page.py
@@ -1,2 +1,2 @@
 def offset(page, size):
-    return 0
+    return (page - 1) * size
"""
WRONG_FIX_DIFF = """--- a/app/services/page.py
+++ b/app/services/page.py
@@ -1,2 +1,2 @@
 def offset(page, size):
-    return 0
+    return 10 if page == 2 else 1
"""


def _git(repository: Path, *arguments: str) -> str:
    """练习仓库提交只用本仓库局部身份，不修改全局 Git 配置。"""
    env = dict(os.environ)
    env.update({
        "GIT_AUTHOR_NAME": "Runner Practice", "GIT_AUTHOR_EMAIL": "practice@example.invalid",
        "GIT_COMMITTER_NAME": "Runner Practice", "GIT_COMMITTER_EMAIL": "practice@example.invalid",
    })
    completed = subprocess.run(
        ["git", "-C", str(repository), *arguments], text=True, encoding="utf-8", errors="replace",
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError(f"practice git failed: {' '.join(arguments)}: {completed.stderr}")
    return completed.stdout.strip()


@dataclass
class PracticeWorkspace:
    """一个包含固定提交、平台登记和已采集基线的完整练习环境。"""

    base: Path
    repository: Path
    data_dir: Path
    db_path: Path
    runtime: RunnerRuntime
    revision: str
    snapshot: Snapshot
    target: TargetSymbol

    def connect(self):
        """打开独立测试连接，调用方负责关闭。"""
        return connect(self.db_path)

    def status(self) -> str:
        """读取原始仓库状态，用于证明执行没有写入用户工作区。"""
        return _git(self.repository, "-c", "core.quotepath=false", "status", "--porcelain=v1", "--untracked-files=all")

    def original_page(self) -> str:
        return (self.repository / PAGE_PATH).read_text(encoding="utf-8")


def make_practice(
    tmp_path: Path, *, timeout_seconds: int = 15, prepare: bool = True, slow_seconds: int = 0,
) -> PracticeWorkspace:
    """动态生成页偏移练习仓库并冻结基线；不提交任何嵌套 Git 仓库。"""
    base = tmp_path / "练习 数据"
    repository = base / "练习 仓库"
    repository.mkdir(parents=True)
    _git(repository, "init", "-b", "main")
    (repository / "app" / "services").mkdir(parents=True)
    (repository / "app" / "__init__.py").write_text("", encoding="utf-8")
    (repository / "app" / "services" / "__init__.py").write_text("", encoding="utf-8")
    (repository / PAGE_PATH).write_text(PAGE_SOURCE, encoding="utf-8")
    (repository / "tests").mkdir()
    test_source = PAGE_TESTS
    if slow_seconds:
        test_source = "import time\n" + test_source + f"\n\ndef test_slow_path():\n    time.sleep({slow_seconds})\n"
    (repository / "tests" / "test_page.py").write_text(test_source, encoding="utf-8")
    _git(repository, "add", ".")
    _git(repository, "commit", "-m", "practice baseline")
    revision = _git(repository, "rev-parse", "HEAD")
    # 快照只取已提交内容，原始目录保留用户未跟踪文件。
    (repository / "请保留 我的草稿.txt").write_text("不得被工作树清理删除\n", encoding="utf-8")

    data_dir = base / "运行 数据"
    db_path = data_dir / "platform.sqlite3"
    data_dir.mkdir(parents=True)
    config = RunnerConfig(
        roots={"practice": base},
        profiles={"page": RunnerProfile(
            python=Path(sys.executable), pytest_args=("-q", "tests/test_page.py"), timeout_seconds=timeout_seconds,
        )},
    )
    runtime = RunnerRuntime(db_path=db_path, data_dir=data_dir, config=config)
    initialize_database(db_path)
    snapshot = Snapshot(repo_id="repo_practice", revision=revision, index_id="index_practice", scope_id="scope_practice")
    target = TargetSymbol(
        symbol_id="symbol_offset", path=PAGE_PATH, qualified_name="app.services.page.offset", line_start=1, line_end=2,
    )
    from app.indexing.workspace import WorkspaceService
    from app.config import Settings
    with runtime_connection(db_path) as db:
        service = WorkspaceService(db, Settings(roots=config.roots), ["practice"])
        service.runner_profiles = config.profiles
        now = datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
        db.execute(
            "INSERT INTO repositories(repo_id,root_key,relative_path,revision,dirty) VALUES (?,?,?,?,1)",
            (snapshot.repo_id, "practice", repository.name, revision),
        )
        db.execute(
            """
            INSERT INTO indexes_registry(index_id,repo_id,scope_id,module,profile,status,config_hash,allowed_paths)
            VALUES (?,?,?,?,?, 'ready', ?, ?)
            """,
            (snapshot.index_id, snapshot.repo_id, snapshot.scope_id, "app/services", "page", service.config_hash("page"),
             json.dumps([PAGE_PATH])),
        )
        db.execute(
            "INSERT INTO symbols(symbol_id,index_id,path,qualified_name,line_start,line_end) VALUES (?,?,?,?,1,2)",
            (target.symbol_id, snapshot.index_id, target.path, target.qualified_name),
        )
        db.execute(
            "INSERT INTO tasks(task_id,index_id,issue,expected,status,version,created_at) VALUES (?,?,?,?,?,?,?)",
            ("task_practice", snapshot.index_id, "第二页重复第一页", "第二页偏移量为10", "generating", 1, now),
        )
        db.execute(
            "INSERT INTO candidates(candidate_id,task_id,symbol_id,rank,reason,evidence) VALUES (?,?,?,?,?,?)",
            ("candidate_practice", "task_practice", target.symbol_id, 1, "人工核对练习", "[]"),
        )
        db.execute(
            """
            INSERT INTO attempts(attempt_id,task_id,seq,symbol_id,status,candidate_id)
            VALUES ('attempt_practice','task_practice',1,?,'generating','candidate_practice')
            """,
            (target.symbol_id,),
        )
        db.commit()

    if prepare:
        with runtime_connection(db_path) as db:
            baseline = prepare_baseline(snapshot, "page", runtime=runtime, db=db)
            with db:
                db.execute(
                    "UPDATE tasks SET baseline_id=?,status='validated',version=version+1 WHERE task_id='task_practice'",
                    (baseline.baseline_id,),
                )
    return PracticeWorkspace(base, repository, data_dir, db_path, runtime, revision, snapshot, target)


class runtime_connection:
    """测试辅助上下文：关闭连接但不吞掉测试异常。"""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.db = None

    def __enter__(self):
        self.db = connect(self.path)
        return self.db

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.db.close()


async def sign_in(client):
    """只在隔离临时库内建立维护者。"""
    setup = (await client.get("/api/v1/sessions/setup")).json()["data"]["needs_setup"]
    login = await client.post("/api/v1/sessions/setup" if setup else "/api/v1/sessions",
                              json={"username":"owner","password":_test_password})
    client.headers["X-CSRF-Token"] = login.json()["data"]["csrf_token"]


from secrets import token_urlsafe
_test_password = token_urlsafe()
