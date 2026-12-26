"""冲突与重试只使用已有测试证据。"""
import json
import sqlite3
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.agent.generate import previous_regressions, propose
from app.api.common import ApiError


def test_regression_names():
    with sqlite3.connect(":memory:") as db:
        db.executescript("""
            CREATE TABLE test_nodes(run_id, node_id, outcome);
            CREATE TABLE runs(run_id, attempt_id, status);
            CREATE TABLE attempts(attempt_id, task_id, seq);
            INSERT INTO attempts VALUES ('old','t',1),('last','t',2),('other','x',3);
            INSERT INTO runs VALUES ('r','last','finished');
            INSERT INTO test_nodes VALUES
                ('b','phone[123]','passed'),('r','phone[123]','failed'),
                ('b','phone[456]','passed'),('r','phone[456]','error'),
                ('b','known','failed'),('r','known','failed'),('r','added','failed');
        """)
        assert previous_regressions(db, "t", "b") == ["phone"]
        assert previous_regressions(db, "x", "b") == []


@pytest.mark.parametrize("flag,code", [("conflict", "RULE_CONFLICT"), ("insufficient", "INSUFFICIENT_EVIDENCE")])
def test_stop_before_patch(monkeypatch, flag, code):
    response = Mock()
    result = {flag: True, "reason": "请核实原规则", "old": "True", "new": "False"}
    response.json.return_value = {"choices": [{"message": {"content": json.dumps(result)}}]}
    post = Mock(return_value=response)
    monkeypatch.setattr("app.agent.generate.httpx.post", post)
    settings = SimpleNamespace(model_name="demo", model_url="unused", model_key="unused")
    symbol = SimpleNamespace(line_start=1, line_end=1, qualified_name="phone", path="a.py")
    with pytest.raises(ApiError) as exc:
        propose(settings, {"issue": "号码", "expected": "11位"}, symbol,
                "def phone(): return True", "保留规则", ["failed[secret]"], ["phone"])
    assert exc.value.code == code
    payload = json.loads(post.call_args.kwargs["json"]["messages"][1]["content"])
    assert payload["failed_nodes"] == ["failed"]
    assert payload["previous_regressions"] == ["phone"]
