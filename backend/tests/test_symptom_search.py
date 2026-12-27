"""只提供行为描述，在不同目录中区分实现、说明文档及只读测试。"""
from types import SimpleNamespace

from app.indexing import snapshot
from app.indexing.overview import discover


def test_symptoms(monkeypatch):
    sources = {
        "app/marks.py": "def average(values): return sum(values) / (len(values)+1)",
        "tools/docs.py": "def cases(): return '六门课总分540，平均分显示77.14，应该是90'",
        "app/rule.py": "def scholarship(attendance): return attendance > 90",
        "tests/test_marks.py": "def test_result(): assert average([1]) == 1",
    }
    entries = [snapshot.Entry(p, "100644", "a"*40, len(v)) for p, v in sources.items()]
    monkeypatch.setattr(snapshot, "list_tree", lambda *_: entries)
    monkeypatch.setattr(snapshot, "blobs", lambda _, items: {i.path: sources[i.path].encode() for i in items})
    service = SimpleNamespace(repository=lambda _: SimpleNamespace(revision="test"), location=lambda _: None)

    def top(query):
        return discover(service, "demo", query)["matches"][0]["name"]

    assert top("六门课总分540，平均分显示77.14，应该是90") == "average"
    assert top("360 算成 72，应该是 90") == "average"
    assert top("平均分合格，出勤率90%仍然未通过奖学金审核") == "scholarship"
    assert top("检查失败 tests/test_marks.py::test_result") == "average"
    assert top("cases") == "cases"
