"""本地 HTTP 模拟验证 GitHub 请求顺序、基线保护及 PR 字段，不接触任何真实远端。"""
from unittest.mock import patch
import httpx
import pytest

from app.api.common import ApiError
from app.config import Settings
from app.publication.github import remote


@pytest.mark.parametrize("moved", [False, True])
def test_github_review(moved):
    calls = []
    revision = "a"*40

    def handler(request):
        import json
        body = json.loads(request.content) if request.content else {}
        calls.append((request.method, request.url.path, body))
        return httpx.Response(200, json={"sha":"b"*40 if moved else revision,
                                         "html_url":"https://example.invalid/1"})

    client = httpx.Client(base_url="https://api.github.com/repos/example/course/",
                          transport=httpx.MockTransport(handler))
    with patch("app.publication.github.httpx.Client", return_value=client):
        args = (Settings(github_token="mock"), "example/course@main", revision,
                "repair/demo", "app/page.py", b"ok", "3/3 passed")
        if moved:
            with pytest.raises(ApiError):
                remote(*args)
            assert len(calls) == 1 and calls[0][0] == "GET"
        else:
            assert remote(*args).endswith("/1")
            assert [r[0] for r in calls] == ["GET","POST","GET","PUT","POST"]
            assert calls[1][2]["ref"] == "refs/heads/repair/demo"
            assert calls[3][2]["branch"] == "repair/demo"
            assert calls[4][2]["base"] == "main" and calls[4][2]["draft"] is True
