"""离线复核已归档运行、固定位置与分母。人工位置独立于模型和启动配置。"""
import json
from pathlib import Path
from xml.etree import ElementTree

root = Path(__file__).parent / "evidence"
results = json.loads((root / "results.json").read_text(encoding="utf8"))
truth = json.loads((root / "alpha.json").read_text(encoding="utf8"))
for label, row in results.items():
    info, run, report = row["attempt"], row["run"], row["report"]
    assert report["cases"][0]["revision"] == truth["revision"]
    assert info["diff"] == (root / (label+".diff")).read_text(encoding="utf8")
    assert info["impact"] and info["rollback"]
    if label == "outside":
        assert not run and any(not x["passed"] and x["name"] == "scope" for x in info["checks"])
        continue
    assert [n["node_id"] for n in run["nodes"]] == truth["nodes"]
    assert [n["before"] for n in run["nodes"]] == ["passed","failed"]
    assert run["passed"] == report["passed"] == (2 if label == "success" else 1)
    for path in report["cases"][0]["evidence"]:
        assert (root / path).is_file()
    suite = ElementTree.parse(root / "runs" / run["run_id"] / "junit.xml").find("testsuite")
    assert int(suite.get("tests")) == 2 and int(suite.get("failures")) == 2-run["passed"]
    print(label, run["passed"], "/", run["total"], run["blockers"])

candidate = results["success"]["task"]["candidates"][0]
assert [candidate["path"],candidate["line"]] == truth["definition"]
predicted = {item.split(" · ")[0] for item in candidate["callers"]}
expected = set(truth["default_calls"])
print("default callback overlap", len(predicted & expected), "/", len(predicted | expected))
assert predicted == expected
print("mean ms",sum(x["report"]["metrics"]["mean_resolution_time_ms"]["numerator"] for x in results.values())/3)
