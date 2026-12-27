"""错误信息应包含下一步，且不回显本机路径、凭据或模型响应。"""
from types import SimpleNamespace

import httpx
import pytest

from app.agent.generate import generation_message
from app.api.common import ApiError
from app.indexing.bootstrap import initialize
from app.indexing.snapshot import git
from app.runner.diagnostics import explain
from app.runner.pytest_runner import _sanitize


def test_default_field_and_missing_import(tmp_path):
    project = tmp_path/"sample"
    project.mkdir()
    (project/"README.md").write_text("密码：  demo-example\n", encoding="utf8")
    (project/"main.py").write_text("from app import store\n",encoding="utf8")
    (project/"app").mkdir()
    source = project/"app/store.py"
    source.write_text('DEFAULT = {"login_password": "demo-example", "api_key":"not-public"}',encoding="utf8")
    with pytest.raises(ApiError) as err:
        initialize(tmp_path, "sample", "HEAD")
    assert "app/store.py" in err.value.message and "not-public" not in err.value.message
    assert not (project/".git").exists()
    source.write_text('DEFAULT = {"login_password": "demo-example"}', encoding="utf8")
    assert initialize(tmp_path, "sample", "HEAD")
    assert git(project, "show", "HEAD:app/store.py") == source.read_bytes()
    assert "demo-example" not in _sanitize(source.read_text(encoding="utf8"), ())


@pytest.mark.parametrize("log,expected", [
    ("ImportError: cannot import name 'json_storage' from 'app'", "app/json_storage.py"),
    ("ModuleNotFoundError: No module named 'PySide6'", "PySide6"),
    ('File "C:/private/path/a.py", line 23\nSyntaxError: bad', "a.py 第 23 行"),
    ("PermissionError: C:/private/file", "权限"),
    ("FileNotFoundError: secret", "缺少文件"),
])
def test_log_is_not_exposed(tmp_path, log, expected):
    runtime = SimpleNamespace(artifact_root=tmp_path, data_dir=tmp_path)
    folder = tmp_path/"runs/r"
    folder.mkdir(parents=True)
    (folder/"pytest.log").write_text(log + "\npassword=hidden", encoding="utf8")
    message = explain(runtime,"r","failed",4)
    assert expected in message
    assert all(s not in message for s in ("private","hidden","secret"))


def test_status_and_service_guidance(tmp_path):
    runtime = SimpleNamespace(artifact_root=tmp_path,data_dir=tmp_path)
    assert "超时" in explain(runtime,"r","timed_out",None)
    assert "可执行" in explain(runtime,"r","failed",5)
    assert "报告" in explain(runtime,"r","failed",1,["JUNIT_INVALID"])
    req = httpx.Request("POST","https://example.invalid")
    for code,label in [(401,"密钥"),(403,"权限"),(404,"模型名称"),(429,"额度"),(503,"503")]:
        exc = httpx.HTTPStatusError("hidden",request=req,response=httpx.Response(code))
        assert label in generation_message(exc) and "hidden" not in generation_message(exc)
    assert "超时" in generation_message(httpx.ReadTimeout("hidden"))
