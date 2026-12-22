"""课程平台的 SQLite 连接、结构校验与一次性初始化入口。"""

import sqlite3
from contextlib import closing
from functools import cache
from pathlib import Path

# 结构版本随迁移递增。文件中的五个显式索引、三个触发器与表一起校验。
SCHEMA_VERSION = 1
_SCHEMA_FILE = Path(__file__).with_name("schema.sql")


def connect(path: Path) -> sqlite3.Connection:
    """为单次请求或后台任务打开连接。调用方应在用完后关闭连接。"""
    # 允许 FastAPI 在线程池中交接同一请求。不同请求和并行任务各用独立连接。
    connection = sqlite3.connect(path, timeout=5.0, check_same_thread=False)
    connection.row_factory = sqlite3.Row  # 行数据既能按列名读取，也能按序号访问。
    connection.execute("PRAGMA foreign_keys = ON")  # 每次打开连接都要单独启用外键。
    return connection


def _objects(connection: sqlite3.Connection) -> dict[str, str]:
    """读取用户定义的表、索引及触发器，排除 SQLite 内部自动索引。"""
    rows = connection.execute(
        "SELECT name, sql FROM sqlite_schema WHERE name NOT GLOB 'sqlite_*'"
    )
    return {row[0]: row[1] for row in rows}


@cache
def _expected_objects() -> dict[str, str]:
    """只在首次检查时构建内存参照库，避免在代码里重复维护结构清单。"""
    with closing(sqlite3.connect(":memory:")) as reference:
        reference.executescript(_SCHEMA_FILE.read_text(encoding="utf-8"))
        return _objects(reference)


def schema_status(connection: sqlite3.Connection) -> tuple[int, int]:
    """校验版本与对象定义，返回数据库结构版本及业务表数量。"""
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    if version != SCHEMA_VERSION:
        raise sqlite3.DatabaseError(f"不支持的数据库结构版本：{version}")

    # 即使版本号正确，约束、表或触发器缺失时也不能报告健康。
    objects = _objects(connection)
    if objects != _expected_objects():
        raise sqlite3.DatabaseError("数据库结构与当前版本不符，请核对数据库文件与迁移记录")
    table_count = sum(sql.startswith("CREATE TABLE") for sql in objects.values())
    return version, table_count


def initialize_database(path: Path) -> None:
    """初始化空库，在已有库上只校验结构。执行失败时回滚全部建表动作。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(connect(path)) as connection, connection:
        # 先取得写锁再判断版本，保证两个同时启动的进程中仅一个执行建表。
        connection.execute("BEGIN IMMEDIATE")
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        if version == 0 and not _objects(connection):
            # executescript 会隐式提交已有事务，改为逐句执行，保留触发器内部的分号。
            statement = ""
            for line in _SCHEMA_FILE.read_text(encoding="utf-8").splitlines(keepends=True):
                statement += line
                if sqlite3.complete_statement(statement):
                    connection.execute(statement)
                    statement = ""
            if statement.strip():
                raise sqlite3.DatabaseError("初始化脚本末尾存在不完整的 SQL 语句")
            connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

        # 校验和建表在同一事务中，拒绝覆盖未知版本及结构不完整的已有数据库。
        schema_status(connection)
