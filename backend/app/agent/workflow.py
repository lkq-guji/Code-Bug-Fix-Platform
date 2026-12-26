"""正式索引与任务状态。所有资源从登录者有权访问的快照向下解析。"""
import json
from contextlib import closing
from datetime import datetime
from uuid import uuid4

from app.api.common import ApiError
from app.domain import core
from app.domain.analysis import AnalysisQuery
from app.indexing.analysis import analyze, module_map
from app.runner.contracts import TargetSymbol
from app.runner.errors import RunnerError
from app.runner.pytest_runner import prepare_baseline
from app.runner.repository import artifact_path, content_sha256, utc_now
from app.runner.validation import _module_name
from app.storage import connect


def recover(path):
    with closing(connect(path)) as db, db:
        db.execute("UPDATE indexes_registry SET status='failed' WHERE status='building'")
        db.execute("UPDATE attempts SET status='failed' WHERE status IN ('testing','generating')")
        db.execute("""UPDATE tasks SET status='interrupted',version=version+1,finished_at=?
                      WHERE status IN ('generating','testing','cancelling')""", (utc_now(),))
        db.execute("UPDATE publications SET status='unknown' WHERE status='pending'")


def require(ok, message="任务状态或版本已变化，请刷新"):
    if not ok:
        raise ApiError(409, "STATE_CONFLICT", message)


def event(db, task, actor, kind, message):
    db.execute("INSERT INTO events(task_id,kind,actor,created_at,payload) VALUES(?,?,?,?,?)",
               (task, kind, actor, utc_now(), json.dumps(message, ensure_ascii=False)))


def check_root(service, runtime, repo):
    root = runtime.config.roots.get(repo.root_key)
    require(root and root.resolve() == service.roots[repo.root_key], "执行器与平台授权根不一致，请核对 runner 配置")


def prepare(service, runtime, index):
    db = service.db
    row, repo = service.registered(index)
    if row["status"] == "ready":
        return service.progress(index)
    problem = service.test_problem(repo, row["profile"])
    if problem:
        raise ApiError(409, "TEST_ENTRY_UNAVAILABLE", problem)
    check_root(service, runtime, repo)
    with db:
        require(db.execute("""UPDATE indexes_registry SET status='building'
                              WHERE index_id=? AND status IN ('queued','failed')""", (index,)).rowcount)
    try:
        handoff = service.handoff(index)
        graph = module_map(index, service.verified_scope(index)[1])
        require(graph.symbols, "没有可解析的符号")
        prepare_baseline(handoff.snapshot, handoff.profile, runtime=runtime, db=db)
        with db:
            for uid, item in graph.symbols.items():
                pos = item.position
                db.execute("INSERT INTO symbols VALUES(?,?,?,?,?,?)",
                           (uid, index, pos.path, _module_name(pos.path) + "." + pos.name, pos.line, item.end))
            for src, dest, edge in graph.graph.edges(data=True):
                if src in graph.symbols:
                    uncertain = edge["uncertain"]
                    db.execute("INSERT INTO refs VALUES(?,?,?,?,?,?,?)",
                               (uuid4().hex, src, dest, edge["line"], edge["column"],
                                "dynamic" if uncertain else "call", 0.5 if uncertain else 1.0))
            db.execute("UPDATE indexes_registry SET status='ready' WHERE index_id=?", (index,))
    except Exception as exc:
        with db:
            db.execute("UPDATE indexes_registry SET status='failed' WHERE index_id=?", (index,))
        if isinstance(exc, RunnerError):
            details = (exc.detail or "").split(",")
            if "COLLECTION_ERROR" in details:
                raise ApiError(409, exc.code, "测试加载失败。请检查测试代码的导入路径和测试环境中的项目依赖。") from exc
            if "NO_TESTS" in details:
                raise ApiError(409, exc.code, "pytest 没有找到可执行的用例，请检查测试文件和函数名，或切换测试入口。") from exc
            raise ApiError(409, exc.code, exc.message) from exc
        raise
    return service.progress(index)


def callers(db, uid):
    return [f"{r[0]}:{r[1]} · {r[2]}" + ("（待复核）" if r[3] == "dynamic" else "")
            for r in db.execute("""SELECT s.path,r.line,s.qualified_name,r.kind FROM refs r
                                   JOIN symbols s ON s.symbol_id=r.caller WHERE callee=? ORDER BY s.path,r.line""", (uid,))]


def paginate(db, sql, args, page, convert, model):
    cursor = page.cursor or "0"
    if not cursor.isascii() or not cursor.isdigit() or len(cursor) > 9:
        raise ApiError(422, "BAD_CURSOR", "无效分页位置")
    offset = int(cursor)
    rows = db.execute(sql + " LIMIT ? OFFSET ?", (*args, page.limit+1, offset)).fetchall()
    return model(items=[convert(r) for r in rows[:page.limit]],
                 next_cursor=str(offset+page.limit) if len(rows) > page.limit else None)


def symbols(db, index, q, uid, page):
    return paginate(db, """SELECT * FROM symbols WHERE index_id=? AND (? IS NULL OR symbol_id=?)
                           AND instr(lower(path||' '||qualified_name), lower(?))>0 ORDER BY path,line_start,symbol_id""",
                    (index, uid, uid, q), page,
                    lambda r: core.SymbolDetail(**target(r).model_dump(), callers=callers(db, r["symbol_id"])),
                    core.SymbolPage)


def target(row):
    return TargetSymbol(**{k: row[k] for k in TargetSymbol.model_fields})


def summary(row):
    return core.TaskSummary(**{k: row[k] for k in core.TaskSummary.model_fields if k != "created_at"},
                            created_at=datetime.fromisoformat(row["created_at"]))


def task_row(service, task):
    row = service.db.execute("SELECT * FROM tasks WHERE task_id=?", (task,)).fetchone()
    if not row:
        raise ApiError(404, "TASK_UNKNOWN", "任务不存在或不可见")
    service.registered(row["index_id"])
    return row


def create(service, body, key):
    db = service.db
    previous = key.lookup(db)
    if previous:
        return previous
    index = body.index_id
    progress = service.progress(index)
    files = service.verified_scope(index)[1]
    result = analyze(index, files, AnalysisQuery(mode="locate", query=body.issue, expected=body.expected,
                                                stack=body.stack or ""))
    matches = result.results
    require(matches, "没有匹配函数，请补充函数名、路径或堆栈行号")

    def save():
        task = uuid4().hex
        db.execute("""INSERT INTO tasks(task_id,index_id,issue,expected,status,created_at,baseline_id)
                      VALUES(?,?,?,?,'awaiting_target',?,?)""",
                   (task, index, body.issue, body.expected, utc_now(), progress.baseline_id))
        for rank, m in enumerate(matches, 1):
            reason = f"{result.route} · 词项 {m.lexical or '—'} · 语义 {m.semantic or '—'}" + (" · 栈帧命中" if m.frame else "")
            db.execute("INSERT INTO candidates VALUES(?,?,?,?,?,?)",
                       (uuid4().hex, task, m.symbol_id, rank, reason, json.dumps([m.snippet])))
        event(db, task, key.actor, "locate", "本地定位完成")
        return task
    return key.record(db, save)


def detail(service, task):
    db = service.db
    row = task_row(service, task)
    candidates = [core.Candidate(id=r["candidate_id"], path=r["path"], symbol=r["qualified_name"],
                                 line=r["line_start"], reason=r["reason"]+"\n"+json.loads(r["evidence"])[0],
                                 callers=callers(db, r["symbol_id"]))
                  for r in db.execute("SELECT * FROM candidates JOIN symbols USING(symbol_id) WHERE task_id=? ORDER BY rank", (task,))]
    attempts = [core.AttemptReceipt(attempt_id=r[0], status=r[1]) for r in db.execute(
        "SELECT attempt_id,status FROM attempts WHERE task_id=? ORDER BY seq", (task,))]
    events = [f"{r[0]} · {r[1]} · {r[2]}" for r in db.execute(
        "SELECT created_at,actor,payload FROM events WHERE task_id=? ORDER BY event_id", (task,))]
    pub = db.execute("""SELECT publication_id,p.status,remote_url FROM publications p JOIN attempts USING(attempt_id)
                        WHERE task_id=? ORDER BY p.rowid DESC LIMIT 1""", (task,)).fetchone()
    suites = [r[0] for r in db.execute("SELECT suite_id FROM suite_cases WHERE task_id=?", (task,))]
    return core.TaskDetail(**summary(row).model_dump(), candidates=candidates, attempts=attempts, events=events,
                           suites=suites, publication=core.Publication(**dict(pub)) if pub else None)


def attempt_row(service, aid):
    row = service.db.execute("SELECT * FROM attempts WHERE attempt_id=?", (aid,)).fetchone()
    if not row:
        raise ApiError(404, "ATTEMPT_UNKNOWN", "找不到对应修复轮次")
    task_row(service, row["task_id"])
    return row


def attempt(service, runtime, aid):
    db = service.db
    row = attempt_row(service, aid)
    diff = None
    artifact = db.execute("SELECT relative_path,sha256 FROM artifacts WHERE attempt_id=? AND kind='diff'", (aid,)).fetchone()
    if artifact:
        try:
            raw = artifact_path(runtime, artifact[0]).read_bytes()
        except (OSError, RunnerError):
            raise ApiError(409, "MISSING_DIFF", "差异制品不可用") from None
        require(content_sha256(raw) == artifact[1], "补丁摘要不一致")
        diff = raw.decode()
    runs = [r[0] for r in db.execute("SELECT run_id FROM runs WHERE attempt_id=? ORDER BY rowid", (aid,))]
    from app.publication.local import applied
    return core.AttemptDetail(local_applied=applied(db, aid), attempt_id=aid, status=row["status"], patch_id=row["patch_id"], diff=diff,
                              checks=json.loads(row["checks"] or "[]"), impact=json.loads(row["impact"] or "[]"),
                              rollback=row["rollback"], runs=runs)


def cancel(service, runtime, task, body, key):
    db = service.db
    task_row(service, task)

    def save():
        require(not db.execute("""SELECT 1 FROM publications JOIN attempts USING(attempt_id)
                                   WHERE task_id=? AND publications.status IN ('pending','unknown')""", (task,)).fetchone())
        require(db.execute("""UPDATE tasks SET status='cancelled',version=version+1,finished_at=?
                              WHERE task_id=? AND version=? AND status NOT IN ('published','cancelled')""",
                           (utc_now(), task, body.version)).rowcount)
        db.execute("UPDATE attempts SET status='failed' WHERE task_id=? AND status IN ('generating','testing')", (task,))
        event(db, task, key.actor, "cancel", body.reason)
        return task
    key.record(db, save)
    for run in db.execute("""SELECT run_id FROM runs JOIN attempts USING(attempt_id)
                             WHERE task_id=? AND runs.status IN ('queued','running')""", (task,)):
        runtime.request_cancel(run[0])
    row = task_row(service, task)
    return core.TaskVersion(task_id=task, status=row["status"], version=row["version"])
