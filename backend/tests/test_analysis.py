"""第三阶段使用小型静态样本验证关系、排序和降级，不需要模型或外部服务。"""

import pytest
from pydantic import ValidationError

from app.domain.analysis import AnalysisQuery
from app.indexing import vectors
from app.indexing.analysis import Map


@pytest.fixture
def index():
    """两个目录包含同名函数，路由分别通过导入别名和模块别名调用。"""
    return Map("a" * 32, (
        ("app/a.py", "a", "def offset(page, size):\n    return (page - 1) * size\n"),
        ("app/b.py", "b", "def offset(): return 1\n"),
        ("app/routes.py", "c", "from .a import offset as move\nimport app.b as other\n"
         "def route(): return move(2, 3) + other.offset()\n"
         "def shadow(move): return move(1)\n"),
        ("app/views.py", "d", "class View:\n    def show(self): pass\n    def run(self): self.show()\n"),
        ("app/bad.py", "e", "def broken(:\n"),
    ))


def test_bindings(index):
    """同名定义必须独立，局部参数遮蔽导入时不能把调用指向原函数。"""
    result = index.search(AnalysisQuery(query="offset"))
    assert result.total == 2 and result.definitions == 7
    assert result.calls == 2 and result.uncertain == 1
    assert len(result.failed) == 1 and result.failed[0].startswith("app/bad.py")
    a, b = result.results
    assert a.symbol_id != b.symbol_id and a.path != b.path
    for match in (a, b):
        assert [(c.name, c.line, c.uncertain) for c in match.callers] == [("route", 3, False)]
    possible = index.search(AnalysisQuery(query="View.show")).results[0]
    assert possible.callers[0].uncertain and possible.callers[0].name == "View.run"


def test_fusion_and_frames(index, monkeypatch):
    """将向量通道替换为可手算次序，验证倒数排名融合与堆栈解析。"""
    ids = index.ids
    monkeypatch.setattr(vectors, "nearest", lambda *_: [ids[1], ids[2], ids[0]])
    response = index.search(AnalysisQuery(mode="locate", query="page", stack='File "app/a.py", line 2'))
    first = response.results[0]
    assert response.route == "hybrid" and len(response.results) == 3
    assert first.path == "app/a.py" and first.frame
    assert first.score == pytest.approx(1 / 61 + 1 / 63)
    assert first.lexical == 1 and first.semantic == 3
    assert "page" in first.matched and first.evidence_line == 1
    assert not index.frames("external.py:12")
    with pytest.raises(ValidationError):
        AnalysisQuery(mode="locate", query="  ")


def test_degraded_search_and_no_hits(index, monkeypatch):
    """向量不可用时只返回真实词项命中或明确栈帧。"""
    def unavailable(*_):
        raise RuntimeError("模拟模型未安装")

    monkeypatch.setattr(vectors, "nearest", unavailable)
    result = index.search(AnalysisQuery(mode="locate", query="翻页后数据没有变化"))
    assert result.route == "bm25" and result.results[0].name == "offset"
    assert result.results[0].semantic is None
    assert not index.search(AnalysisQuery(mode="locate", query="zzzzzz")).results
    stack = index.search(AnalysisQuery(mode="locate", query="zzzzzz", stack="app/routes.py:3"))
    assert stack.results[0].frame and stack.results[0].score == 0


def test_long_function_evidence_and_paging(monkeypatch):
    """长函数命中分支保留真实行号。超过 30 个定义时分页不漏项。"""
    code = "def check():\n" + ("    value = 1\n" * 45) + "    return missing_field\n"
    code += "".join(f"def f{i}(): pass\n" for i in range(31))
    analysis = Map("b" * 32, (("app/main.py", "file", code),))
    monkeypatch.setattr(vectors, "nearest", lambda *_: [])
    hit = analysis.search(AnalysisQuery(mode="locate", query="missing_field")).results[0]
    assert hit.line == 1 and hit.evidence_line > 35 and "missing_field" in hit.snippet
    assert len(analysis.search(AnalysisQuery()).results) == 30
    assert len(analysis.search(AnalysisQuery(offset=30)).results) == 2


def test_unknown_receiver_does_not_create_method_reference():
    index = Map("c" * 32, (
        ("app/source.py", "file", "class Cache:\n    def get(self): pass\ndef handler(request): return request.headers.get('key')\n"),
    ))
    assert not index.search(AnalysisQuery(query="Cache.get")).results[0].callers
