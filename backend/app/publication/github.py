"""只有已配置的课程目标可发布。先核验远端基线，再创建新分支和草稿 PR。"""
import base64
import re
from uuid import uuid4

import httpx

from app.agent.workflow import attempt, attempt_row, event, require, task_row
from app.domain.core import Publication
from app.runner.repository import utc_now, content_sha256
from app.runner.service import get_run
from app.runner.worktree import IsolatedWorktree, run_git


def remote(settings, destination, revision, branch, path, content, description):
    repo, base = destination.split("@")
    with httpx.Client(base_url=f"https://api.github.com/repos/{repo}/", timeout=20,
                      headers={"Authorization": "Bearer " + settings.github_token}) as client:
        head = client.get("commits/"+base).raise_for_status().json()
        require(head["sha"] == revision, "远端基准已移动，请重新登记并验证")
        client.post("git/refs", json={"ref": "refs/heads/"+branch, "sha": revision}).raise_for_status()
        sha = client.get("contents/"+path, params={"ref": revision}).raise_for_status().json()["sha"]
        client.put("contents/"+path, json={"message": "Fix reviewed module behavior", "branch": branch,
                   "sha": sha, "content": base64.b64encode(content).decode()}).raise_for_status()
        return client.post("pulls", json={"base": base, "head": branch, "draft": True,
                           "title": "Review single-module repair", "body": description}).raise_for_status().json()["html_url"]


def publish(service, runtime, aid, body, key):
    db, settings = service.db, service.settings
    row = attempt_row(service, aid)
    tid = row["task_id"]
    task = task_row(service, tid)

    def read(pid):
        record = db.execute("SELECT publication_id,status,remote_url FROM publications WHERE publication_id=?", (pid,)).fetchone()
        return Publication(**dict(record))

    if old := key.lookup(db):
        return read(old)
    index, repo = service.registered(task["index_id"])
    evidence = ("Platform-generated checks only (may cover syntax only). "
                "No project tests. Verify behavior manually before merging.\n"
                if index["profile"] == "auto_checks" else "")
    info = attempt(service, runtime, aid)
    require(info.status == "passed" and body.patch_id == info.patch_id and info.runs and info.runs[-1] == body.run_id
            and repo.revision == body.base_revision, "审批与补丁、最新运行或提交不一致")
    result = get_run(body.run_id, db=db, runtime=runtime)
    require(result.status == "finished" and result.total and not result.blockers and result.total == result.passed,
            "存在未通过测试或阻断项")
    destination = settings.publish_targets.get(body.target, "")
    require(settings.github_token and re.fullmatch(r"[\w.-]+/[\w.-]+@[\w./-]+", destination),
            "尚未授权该课程仓库、分支或令牌")
    path = db.execute("SELECT path FROM symbols WHERE symbol_id=?", (row["symbol_id"],)).fetchone()[0]
    digest = content_sha256(info.diff.encode())
    with IsolatedWorktree(service.location(repo), runtime.worktree_root, repo.revision, prefix="publish") as wt:
        require(run_git(wt.path, ["apply", "-"], input_bytes=info.diff.encode()).returncode == 0, "差异无法复现")
        content = (wt.path / path).read_bytes()
    pid, approval = uuid4().hex, uuid4().hex

    def reserve():
        current = task_row(service, tid)
        require(db.execute("SELECT 1 FROM artifacts WHERE artifact_id=? AND sha256=?", (body.patch_id,digest)).fetchone(),
                "差异摘要已变更")
        require(current["status"] == "review" and current["version"] == body.version)
        require(not db.execute("""SELECT 1 FROM publications JOIN attempts USING(attempt_id)
                                   WHERE task_id=? AND publications.status IN ('unknown','pending','published')""", (tid,)).fetchone(),
                "已有发布记录，请核对远端")
        require(db.execute("SELECT run_id FROM runs WHERE attempt_id=? ORDER BY rowid DESC LIMIT 1", (aid,)).fetchone()[0] == body.run_id)
        db.execute("INSERT INTO approvals VALUES(?,?,?,?,?,?,?,?,?)",
                   (approval, aid, body.run_id, body.patch_id, key.actor, destination, repo.revision, utc_now(), body.version))
        db.execute("INSERT INTO publications VALUES(?,?,?,?,'pending',NULL,?)", (pid, aid, destination, body.patch_id, approval))
        event(db, tid, key.actor, "approve", f"审批 {destination} · repair/{pid} · {body.run_id}")
        return pid

    actual = key.record(db, reserve)
    if actual != pid:
        return read(actual)
    url = None
    try:
        url = remote(settings, destination, repo.revision, "repair/"+pid, path, content,
                     f"{evidence}{result.passed}/{result.total} passed\n" + "\n".join(info.impact) + "\n" + info.rollback)
        status = "published"
    except Exception:
        status = "unknown"
    with db:
        db.execute("UPDATE publications SET status=?,remote_url=? WHERE publication_id=?", (status, url, pid))
        db.execute("UPDATE tasks SET status=?,version=version+1 WHERE task_id=?", ("published" if url else "review", tid))
        event(db, tid, key.actor, status, url or "未能确认远端结果，请核对基准、权限及分支，禁止自动重发")
    return read(pid)
