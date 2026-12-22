"""验证建库可重入、失败回滚以及跨模块联调依赖的数据库边界。"""

import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from app.storage import connect, initialize_database, schema_status


class DatabaseTests(unittest.TestCase):
    """每个测试独立创建带中文和空格的目录，避免改写开发数据。"""

    def setUp(self) -> None:
        """准备隔离库路径，关闭所有测试连接后自动清理。"""
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "联调 数据" / "test.sqlite3"

    def test_parallel_start_and_restart(self) -> None:
        """并行首次启动只建一次库，重启保留已有数据与约束。"""
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(initialize_database, [self.path] * 4))

        with closing(connect(self.path)) as db, db:
            self.assertEqual(schema_status(db), (1, 16))
            self.assertEqual(db.execute("PRAGMA foreign_keys").fetchone()[0], 1)
            self.assertGreater(db.execute("PRAGMA busy_timeout").fetchone()[0], 0)
            db.execute("INSERT INTO repositories VALUES ('r1','course','sample','abc',0)")

        initialize_database(self.path)
        with closing(connect(self.path)) as db:
            row = db.execute("SELECT revision FROM repositories WHERE repo_id='r1'").fetchone()
            self.assertEqual(row["revision"], "abc")
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_rollback_incomplete_schema(self) -> None:
        """模拟第二条建表语句出错，第一张表和版本号均不得留下。"""
        script = self.path.parent.parent / "broken.sql"
        script.write_text("CREATE TABLE sample(n);\nCREATE TABLE sample(n);", encoding="utf-8")
        with patch("app.storage._SCHEMA_FILE", script):
            with self.assertRaisesRegex(sqlite3.DatabaseError, "already exists"):
                initialize_database(self.path)
        with closing(connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM sqlite_schema").fetchone()[0], 0)
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 0)
        initialize_database(self.path)

    def test_damaged_schema_is_rejected(self) -> None:
        """已有库的审批约束被移除后，健康检查和重启均应拒绝继续。"""
        initialize_database(self.path)
        with closing(connect(self.path)) as db:
            db.execute("DROP TRIGGER check_approval")
            with self.assertRaises(sqlite3.DatabaseError):
                schema_status(db)
        with self.assertRaises(sqlite3.DatabaseError):
            initialize_database(self.path)

    def test_runner_and_publication_boundaries(self) -> None:
        """用一个已标注任务覆盖候选归属、基线、活动运行唯一性及审批约束。"""
        initialize_database(self.path)
        with closing(connect(self.path)) as db, db:
            # 建立合法快照、冻结基线和排名第一的候选，供后续轮次引用。
            db.executescript("""
                INSERT INTO repositories VALUES ('r','course','demo','abc',0);
                INSERT INTO indexes_registry
                    VALUES ('i','r','scope','app','page','ready','hash','[]');
                INSERT INTO symbols VALUES ('s','i','page.py','offset',1,2);
                INSERT INTO runs(run_id,index_id,profile,status)
                    VALUES ('base','i','page','finished');
                INSERT INTO tasks(task_id,index_id,issue,expected,status,created_at,baseline_id)
                    VALUES ('t','i','分页重复','第二页','testing','2026-01-01','base');
                INSERT INTO candidates VALUES ('c','t','s',1,'命中断言','[]');
            """)
            # 轮次只能绑定本任务的候选。
            attempt = """
                INSERT INTO attempts(attempt_id,task_id,seq,symbol_id,patch_id,status,candidate_id)
                VALUES ('a','t',1,'s','p','validated',?)
            """
            with self.assertRaisesRegex(sqlite3.IntegrityError, "STALE_TARGET"):
                db.execute(attempt, ("absent",))
            db.execute(attempt, ("c",))

            # API-07 同一轮次只允许一次排队，测试配置须与基线一致。
            run = """
                INSERT INTO runs(run_id,index_id,attempt_id,baseline_id,profile,status)
                VALUES (?, 'i', 'a', 'base', ?, 'queued')
            """
            with self.assertRaisesRegex(sqlite3.IntegrityError, "BASELINE_MISMATCH"):
                db.execute(run, ("u1", "other"))
            db.execute(run, ("u1", "page"))
            with self.assertRaisesRegex(sqlite3.IntegrityError, "UNIQUE"):
                db.execute(run, ("u2", "page"))

            # 即使执行返回 0，缺少人工批准仍不得登记远端提交。
            db.execute("UPDATE runs SET status='finished',exit_code=0 WHERE run_id='u1'")
            with self.assertRaisesRegex(sqlite3.IntegrityError, "REVIEW_REQUIRED"):
                db.execute("""
                    INSERT INTO publications(publication_id,attempt_id,target,patch_id,status)
                    VALUES ('pub','a','course','p','pending')
                """)
