"""使用真实练习仓库与临时账户。只替换模型响应，不替换校验器或 pytest。"""
import json
import time
from unittest.mock import Mock, patch
from uuid import uuid4

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from tests.runner.support import make_practice


def test_model_retry_history_and_cancel(tmp_path):
    sample = make_practice(tmp_path, prepare=False)
    cfg = Settings(local_workspace=True, db_path=tmp_path/"db.sqlite", accounts_path=tmp_path/"accounts.json",
                   runner_config=tmp_path/"runner.json", runner_data_dir=tmp_path/"artifacts",
                   roots=sample.runtime.config.roots, model_name="stub", model_url="https://example.invalid",
                   model_key="mock")
    cfg.runner_config.write_text(sample.runtime.config.model_dump_json(), encoding="utf8")
    with TestClient(create_app(cfg), base_url="http://localhost", headers={"Origin":"http://localhost"}) as client:
        def post(url, body, code=202, key=None):
            r = client.post("/api/v1/"+url, json=body, headers={"Idempotency-Key":key or uuid4().hex})
            assert r.status_code == code, r.text
            return r.json().get("data")

        def get(url):
            return client.get("/api/v1/"+url).json()["data"]

        client.headers["X-CSRF-Token"] = post("sessions/setup", {"username":"owner","password":uuid4().hex},200)["csrf_token"]
        rid = post("repositories", {"root_key":"practice","relative_path":sample.repository.name,"ref":"HEAD"},201)["repo_id"]
        idx = post(f"repositories/{rid}/indexes", {"module":"app/services","profile":"page"})["index_id"]
        assert post(f"indexes/{idx}/prepare",{},200)["status"] == "ready"
        assert get(f"indexes/{idx}/symbols?q=offset")["items"][0]["qualified_name"] == "app.services.page.offset"
        issue = {"index_id":idx,"issue":"offset page second","expected":"page size"}
        tid = post("tasks",issue)["task_id"]
        url = "tasks/"+tid
        body = dict(version=1, candidate_id=get(url)["candidates"][0]["id"])
        response = Mock()
        response.json.return_value = {"choices":[{"message":{"content":json.dumps(
            {"old":"return 0","new":"return (page - 1) * size","reason":"分页未偏移"})}}]}
        with patch("app.agent.generate.httpx.post",side_effect=[TimeoutError(),response]) as model:
            first = post(url+"/attempts",body,key="one-call")
            assert first["status"] == "failed"
            assert post(url+"/attempts",body,key="one-call") == first and model.call_count == 1
            post(url+"/attempts",body,409)
            body.update(version=get(url)["version"], previous_attempt_id=first["attempt_id"], reason="连接已恢复")
            second = post(url+"/attempts",body)
            assert model.call_count == 2 and second["status"] == "validated"
            assert "test_second_page" in str(model.call_args)
            assert "assert offset" not in str(model.call_args)
        attempt = "attempts/"+second["attempt_id"]
        args = {"patch_id":get(attempt)["patch_id"],"profile":"page"}
        run = post(attempt+"/runs",args)
        for _ in range(150):
            result = get("runs/"+run["run_id"])
            if result["status"] == "finished":
                break
            time.sleep(.1)
        assert result["passed"] == 3
        assert get(url)["status"] == "review"
        local = dict(action="apply", patch_id=args["patch_id"], run_id=run["run_id"], version=get(url)["version"])
        path = sample.repository / "app/services/page.py"
        original = path.read_bytes()
        assert post(attempt+"/local", local, 200)
        assert get(attempt)["local_applied"]
        modified = path.read_bytes()
        assert modified != original and b"(page - 1)" in modified
        local["action"] = "undo"
        path.write_bytes(modified+b"# personal edit")
        post(attempt+"/local", local, 409)
        assert path.read_bytes().endswith(b"personal edit")
        path.write_bytes(modified)
        assert post(attempt+"/local", local, 200) is False
        assert path.read_bytes() == original
        post(url+"/cancel", {"version":1,"reason":"过期"},409)
        post(url+"/cancel", {"version":get(url)["version"],"reason":"取消发布"})
        assert get("tasks?repo_id="+rid+"&status=cancelled")["items"][0]["task_id"] == tid
        post(attempt+"/runs",args,409)
        assert sample.original_page().endswith("return 0\n")


def test_recheck_after_persistent_git_interrupt(tmp_path):
    """两次 Git 中断后保留原补丁，重查不生成新轮次，也不允许重查已通过的方案。"""
    from subprocess import CompletedProcess
    from app.runner.worktree import run_git
    from tests.runner.support import CORRECT_DIFF

    sample = make_practice(tmp_path, prepare=False)
    cfg = Settings(local_workspace=True, db_path=tmp_path/"db.sqlite", accounts_path=tmp_path/"accounts.json",
                   runner_config=tmp_path/"runner.json", runner_data_dir=tmp_path/"artifacts",
                   roots=sample.runtime.config.roots)
    cfg.runner_config.write_text(sample.runtime.config.model_dump_json(), encoding="utf8")
    with TestClient(create_app(cfg), base_url="http://localhost", headers={"Origin":"http://localhost"}) as client:
        def post(url, body, key=None):
            r = client.post("/api/v1/"+url, json=body, headers={"Idempotency-Key":key or uuid4().hex})
            assert r.is_success, r.text
            return r.json()["data"]

        def get(url):
            return client.get("/api/v1/"+url).json()["data"]

        client.headers["X-CSRF-Token"] = post("sessions/setup", {"username":"owner","password":uuid4().hex})["csrf_token"]
        rid = post("repositories", {"root_key":"practice","relative_path":sample.repository.name,"ref":"HEAD"})["repo_id"]
        idx = post(f"repositories/{rid}/indexes", {"module":"app/services","profile":"page"})["index_id"]
        post(f"indexes/{idx}/prepare", {})
        url = "tasks/"+post("tasks", {"index_id":idx,"issue":"offset page second","expected":"page size"})["task_id"]
        body = dict(version=1, candidate_id=get(url)["candidates"][0]["id"], diff=CORRECT_DIFF)

        def interrupted(path, args, **kwargs):
            if "status" in args:
                return CompletedProcess(args, 3221225786, b"", b"")
            return run_git(path, args, **kwargs)

        with patch("app.runner.validation.run_git", side_effect=interrupted):
            first = post(url+"/attempts", body)
        assert first["status"] == "rejected"
        attempt = "attempts/"+first["attempt_id"]
        result = post(attempt+"/recheck", {}, "same-recheck-key")
        assert result["status"] == "validated"
        assert post(attempt+"/recheck", {}, "same-recheck-key") == result
        assert len(get(url)["attempts"]) == 1
        assert get(attempt)["diff"] == CORRECT_DIFF
        assert client.post("/api/v1/"+attempt+"/recheck", json={},
                           headers={"Idempotency-Key":uuid4().hex}).status_code == 409
