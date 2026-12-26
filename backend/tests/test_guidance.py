"""仓库导览、失败线索与生成检查的回归测试。"""
import ast
from types import SimpleNamespace

from app.indexing.overview import failure_hints, warning
from app.runner.automatic import boundaries


def test_scan_flags_only_risky_nodes():
    sample = ast.parse("def add(items=[]): return 1 / 0")
    assert len([node for node in ast.walk(sample) if warning(node)]) == 2
    assert not any(warning(node) for node in ast.walk(ast.parse("def safe(items=None): return 1 / 2")))


def test_failure_hint_uses_only_matching_test_and_module():
    doc = SimpleNamespace(info=SimpleNamespace(access="readonly", path="tests/test_api.py"),
                          text="def test_one(): render_image(external())\ndef test_two(): other()")
    key = "tests/test_api.py::test_one[alpha]"
    nodes = [dict(outcome="failed", node_id=key), dict(outcome="passed", node_id="tests/test_api.py::test_two")]
    assert failure_hints([doc], nodes, {"render_image", "other"}) == {key: ["render_image"]}


def test_only_recognized_integer_validators_receive_boundary_checks():
    source = 'def validate_age(age) -> int:\n    """校验 1～30 岁"""\n    return age'
    assert list(boundaries("src/pkg/rules.py", source)) == [("pkg.rules", "validate_age", 1, 30)]
    assert not list(boundaries("pkg/rules.py", source.replace("int", "str")))
    assert not list(boundaries("pkg/rules.py", source.replace("1～30", "1～30 或 40～60")))
