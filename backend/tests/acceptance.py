"""单模块验收，每次运行使用独立数据库。需先执行 evaluation/alpha_case.py。"""
import difflib
import json
import subprocess
import time
from pathlib import Path
from uuid import uuid4
from unittest.mock import patch

from fastapi.testclient import TestClient
from app.config import Settings
from app.main import create_app

root = Path("var/acceptance").resolve()
repo = root / "repos/tiles"
out = root / uuid4().hex
module = "src/titiler/core/titiler/core"
path = module + "/utils.py"
profile = "titiler_rendering"
revision = "507a96cec8ae16be42a1dacdc77400736ca54299"
issue = "render_image 自动输出时 colormap 的 alpha 为 50，返回 JPEG 丢失透明度"
expected = "保留半透明像素，自动返回 PNG，完全不透明继续返回 JPEG"
old = "ImageType.jpeg if mask.all() else ImageType.png"
new = "ImageType.jpeg if (mask == dtype_ranges[str(mask.dtype)][1]).all() else ImageType.png"


def diff(replacement):
    source = subprocess.check_output(["git", "show", revision+":"+path], cwd=repo).decode()
    return "".join(difflib.unified_diff(source.splitlines(True), source.replace(old, replacement).splitlines(True),
                                        "a/"+path, "b/"+path))


def main():
    out.mkdir()
    print(out.name, flush=True)
    settings = Settings(db_path=out/"platform.db", accounts_path=out/"accounts.json", roots={"course": root/"repos"},
                        runner_config=root/"config.json", runner_data_dir=out/"runner",
                        model_url="", model_key="", model_name="", github_token="", publish_targets={})
    with TestClient(create_app(settings), base_url="http://localhost", headers={"Origin":"http://localhost"}) as client:
        def call(url, data=None):
            response = (client.get("/api/v1/"+url) if data is None else
                        client.post("/api/v1/"+url, json=data, headers={"Idempotency-Key":uuid4().hex}))
            assert response.is_success, (url, response.text[:400])
            return response.json()["data"]

        client.headers["X-CSRF-Token"] = call("sessions/setup", {"username":"owner","password":uuid4().hex})["csrf_token"]
        rid = call("repositories", {"root_key":"course","relative_path":"tiles","ref":revision})["repo_id"]
        idx = call(f"repositories/{rid}/indexes", {"module":module,"profile":profile})["index_id"]
        index = call(f"indexes/{idx}/prepare", {})
        assert index["status"] == "ready"
        symbol = call(f"indexes/{idx}/symbols?q=render_image")["items"][0]
        assert symbol["callers"]
        results = {}
        for label, change in [("success", diff(new)), ("outside",diff(new).replace(path,"other/service.py")),
                              ("failure",diff("ImageType.jpeg"))]:
            task = call("tasks", {"index_id":idx,"issue":issue,"expected":expected})
            url = "tasks/"+task["task_id"]
            task = call(url)
            candidate = next(c for c in task["candidates"] if c["symbol"].endswith(".render_image"))
            attempt = call(url+"/attempts", {"version":task["version"],"candidate_id":candidate["id"],"diff":change})
            aid = "attempts/"+attempt["attempt_id"]
            info = call(aid)
            print(label, info["status"], [c for c in info["checks"] if not c["passed"]], flush=True)
            run = None
            if label == "outside":
                assert info["status"] == "rejected"
            else:
                assert info["status"] == "validated"
                run_id = call(aid+"/runs", {"patch_id":info["patch_id"],"profile":profile})["run_id"]
                for _ in range(500):
                    run = call("runs/"+run_id)
                    if run["status"] not in ("queued","running"):
                        break
                    time.sleep(.2)
                print(run["passed"], run["blockers"], flush=True)
                assert run["status"] == "finished" and run["passed"] == (2 if label=="success" else 1)
            suite = call("suites", {"repo_id":rid,"name":label,"cases":[{"case_id":label,"truth_ref":"alpha",
                          "source_type":"historical","task_id":task["task_id"]}]})
            report = "reports/"+suite["suite_id"]
            (out/(label+".md")).write_bytes(client.get("/api/v1/"+report+"?format=md").content)
            results[label] = dict(task=call(url), attempt=call(aid), run=run, report=call(report))
            if label == "success":
                approval = dict(version=call(url)["version"],target="course",run_id=run_id,
                                patch_id=info["patch_id"],base_revision=revision,confirmed=True)
                assert client.post("/api/v1/"+aid+"/pull-requests",json=approval,
                                   headers={"Idempotency-Key":uuid4().hex}).status_code == 409
                settings.github_token = "mock"
                settings.publish_targets = {"course":"example/tiles@main"}
                with patch("app.publication.github.remote", return_value="https://example.invalid/mock") as mock:
                    assert call(aid+"/pull-requests",approval)["status"] == "published"
                    mock.assert_called_once()
                settings.github_token = ""
        assert len(call("tasks?repo_id="+rid)["items"]) == 3
        (out/"results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf8")
        assert not subprocess.check_output(["git","status","--porcelain"], cwd=repo)


if __name__ == "__main__":
    main()
