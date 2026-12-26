"""本机工作区只写入已验证的单文件差异。撤销前比对整个文件。"""
import os
import shutil
import tempfile
from pathlib import Path
from typing import Literal

from app.agent.workflow import attempt, attempt_row, event, require, task_row
from app.domain.common import Contract, Identifier
from app.indexing import snapshot
from app.runner.service import get_run
from app.runner.worktree import IsolatedWorktree, run_git


class LocalEdit(Contract):
    action: Literal["apply", "undo"]
    patch_id: Identifier
    run_id: Identifier
    version: int


def applied(db, aid):
    row = db.execute("SELECT kind FROM events WHERE kind IN (?,?) ORDER BY rowid DESC LIMIT 1",
                     ("apply:"+aid, "undo:"+aid)).fetchone()
    return bool(row and row[0].startswith("apply:"))


def edit(service, runtime, aid, body, key):
    db = service.db
    row = attempt_row(service, aid)
    task = task_row(service, row["task_id"])
    require(service.settings.local_workspace, "仅本机工作区可写入文件")
    if key.lookup(db):
        return applied(db, aid)
    info = attempt(service, runtime, aid)
    undo = body.action == "undo"
    require(info.status == "passed" and info.patch_id == body.patch_id and info.runs
            and info.runs[-1] == body.run_id and info.diff, "请先验证当前补丁")
    result = get_run(body.run_id, db=db, runtime=runtime)
    require(result.status == "finished" and not result.blockers and result.total == result.passed > 0,
            "检查尚未全部通过")
    index = task["index_id"]
    repo, docs, _ = service.verified_scope(index)
    name = db.execute("SELECT path FROM symbols WHERE symbol_id=? AND index_id=?",
                      (row["symbol_id"], index)).fetchone()[0]
    require(any(d.info.path == name and d.info.access == "source" for d in docs), "目标超出授权范围")
    root = service.location(repo)
    target = root / name
    require(target.is_file() and target.resolve() == target and target.resolve().is_relative_to(root)
            and target.stat().st_nlink == 1, "目标不可用或存在链接")
    with IsolatedWorktree(root, runtime.worktree_root, repo.revision, prefix="local") as wt:
        before = (wt.path / name).read_bytes()
        require(run_git(wt.path, ["apply", "-"], input_bytes=info.diff.encode()).returncode == 0, "无法复现已验证差异")
        after = (wt.path / name).read_bytes()
    if undo:
        before, after = after, before
    actual = target.read_bytes()
    if actual != before and actual == before.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"):
        before = actual
        after = after.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    require(actual == before, "文件与预期版本不同，已保留本地改动。请先核对差异。")

    def save():
        current = task_row(service, row["task_id"])
        require(current["version"] == body.version and (undo or current["status"] == "review")
                and applied(db, aid) == undo, "任务已变化，请刷新")
        require(snapshot.resolve_ref(root, "HEAD") == repo.revision, "本地提交已变化，请重新分析")
        require(not snapshot.git(root, "diff", "--cached", "--name-only", "--", name), "目标文件已暂存，未覆盖")
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as tmp:
            temp = Path(tmp.name)
            tmp.write(after)
        try:
            shutil.copymode(target, temp)
            event(db, row["task_id"], key.actor, body.action+":"+aid, ("撤销 " if undo else "写入 ")+name)
            require(target.resolve() == target and target.read_bytes() == before, "文件已变化，未覆盖")
            os.replace(temp, target)
        finally:
            temp.unlink(missing_ok=True)
        return aid

    key.record(db, save)
    return applied(db, aid)
