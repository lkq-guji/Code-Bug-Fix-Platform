"""补丁静态校验的练习样本：正确修复接受，越界、语法和超限整份拒绝。"""

from __future__ import annotations

import difflib

import pytest

from app.runner.validation import MAX_CHANGED_LINES, validate_patch
from tests.runner.support import CORRECT_DIFF, PAGE_PATH, PAGE_SOURCE, PAGE_TESTS, make_practice


def unified(path: str, before: str, after: str) -> str:
    """用标准库生成真实 Git 风格单文件差异，避免手写错行号。"""
    return "".join(difflib.unified_diff(
        before.splitlines(keepends=True), after.splitlines(keepends=True),
        fromfile=f"a/{path}", tofile=f"b/{path}", n=3,
    ))


def validate(workspace, diff: str):
    """所有静态测试都经过真实临时 Git 仓库和平台数据库绑定。"""
    with workspace.connect() as db:
        return validate_patch(
            workspace.snapshot, [PAGE_PATH], workspace.target, diff, runtime=workspace.runtime, db=db,
        )


def test_correct_patch_passes_without_touching_original_workspace(tmp_path):
    """正确补丁通过全部检查，原 HEAD、跟踪文件和未跟踪草稿均保持原样。"""
    workspace = make_practice(tmp_path, prepare=False)
    before_status = workspace.status()
    result = validate(workspace, CORRECT_DIFF)
    assert result.passed is True
    assert result.patch_id and result.patch_id.startswith("patch_")
    assert result.sha256 == __import__("hashlib").sha256(CORRECT_DIFF.encode()).hexdigest()
    assert all(item.passed for item in result.checks)
    assert {item.name for item in result.checks} >= {
        "diff_format", "scope", "change_size", "snapshot_binding", "target_before",
        "apply_check", "actual_diff", "syntax", "target_after", "function_scope", "cleanup",
    }
    assert workspace.original_page() == PAGE_SOURCE
    assert workspace.status() == before_status
    assert "请保留 我的草稿.txt" in before_status
    assert not workspace.runtime.worktree_root.exists() or list(workspace.runtime.worktree_root.iterdir()) == []


def test_patch_modifying_tests_is_rejected_as_a_whole(tmp_path):
    """生产代码与测试断言同时修改时，整份差异拒绝，测试和源码均保持原样。"""
    workspace = make_practice(tmp_path, prepare=False)
    changed_tests = PAGE_TESTS.replace("offset(2, 10) == 10", "offset(2, 10) == 0")
    diff = CORRECT_DIFF + unified("tests/test_page.py", PAGE_TESTS, changed_tests)
    result = validate(workspace, diff)
    assert result.passed is False
    assert result.patch_id is None
    assert any(item.name == "diff_format" and not item.passed for item in result.checks)
    assert (workspace.repository / "tests/test_page.py").read_text(encoding="utf-8") == PAGE_TESTS
    assert workspace.original_page() == PAGE_SOURCE


def test_test_only_patch_is_rejected_by_scope(tmp_path):
    """即使测试文件出现在所谓授权清单中，也不能绕过首版生产源码限制。"""
    workspace = make_practice(tmp_path, prepare=False)
    changed = PAGE_TESTS.replace("offset(2, 10) == 10", "offset(2, 10) == 0")
    diff = unified("tests/test_page.py", PAGE_TESTS, changed)
    with workspace.connect() as db:
        result = validate_patch(workspace.snapshot, ["tests/test_page.py"], workspace.target.model_copy(
            update={"path": "tests/test_page.py", "qualified_name": "tests.test_page.test_second_page", "line_end": 9}
        ), diff, runtime=workspace.runtime, db=db)
    assert result.passed is False
    assert next(item for item in result.checks if item.name == "scope").passed is False


def test_syntax_error_is_rejected_with_line(tmp_path):
    """路径合法但目标函数存在语法错误时，停止在执行之前并报告位置。"""
    workspace = make_practice(tmp_path, prepare=False)
    broken = PAGE_SOURCE.replace("return 0", "return (")
    result = validate(workspace, unified(PAGE_PATH, PAGE_SOURCE, broken))
    assert result.passed is False
    syntax = next(item for item in result.checks if item.name == "syntax")
    assert syntax.passed is False and syntax.path == PAGE_PATH and syntax.line == 2
    assert workspace.original_page() == PAGE_SOURCE


def test_change_outside_confirmed_function_is_rejected(tmp_path):
    """合法函数内修复夹带模块级新增行，按新文件位置报告并整份拒绝。"""
    workspace = make_practice(tmp_path, prepare=False)
    changed = "DEBUG = True\n" + PAGE_SOURCE.replace("return 0", "return (page - 1) * size")
    result = validate(workspace, unified(PAGE_PATH, PAGE_SOURCE, changed))
    assert result.passed is False
    check = next(item for item in result.checks if not item.passed)
    assert check.name == "function_scope" and check.path == PAGE_PATH and check.line == 1


def test_more_than_limit_lines_rejected_before_worktree(tmp_path):
    """增删合计超过 120 行时直接拒绝，不创建可执行测试的候选副本。"""
    workspace = make_practice(tmp_path, prepare=False)
    additions = "".join(f"    step_{index} = {index}\n" for index in range(MAX_CHANGED_LINES))
    changed = "def offset(page, size):\n" + additions + "    return page\n"
    result = validate(workspace, unified(PAGE_PATH, PAGE_SOURCE, changed))
    assert result.passed is False
    check = next(item for item in result.checks if not item.passed)
    assert check.name == "change_size"
    assert not workspace.runtime.worktree_root.exists()


@pytest.mark.parametrize(("diff", "reason"), [
    ("--- a/../outside.py\n+++ b/../outside.py\n@@ -1 +1 @@\n-x = 1\n+x = 2\n", "diff_format"),
    ("--- /etc/passwd\n+++ /etc/passwd\n@@ -1 +1 @@\n-x = 1\n+x = 2\n", "diff_format"),
    ("diff --git a/app/services/page.py b/app/services/changed.py\n--- a/app/services/page.py\n+++ b/app/services/changed.py\n@@ -1 +1 @@\n-x = 1\n+x = 2\n", "diff_format"),
    ("diff --git a/app/services/page.py b/app/services/page.py\nold mode 100644\nnew mode 100755\n", "diff_format"),
    ("diff --git a/app/services/page.py b/app/services/page.py\nnew file mode 100644\n--- /dev/null\n+++ b/app/services/page.py\n@@ -0,0 +1 @@\n+x = 1\n", "diff_format"),
    ("diff --git a/app/services/page.py b/app/services/page.py\nGIT binary patch\nliteral 0\n", "diff_format"),
    ("--- a/app/services/page.py\n+++ b/app/services/page.py\n@@ -1,3 +1,2 @@\n def offset(page, size):\n", "diff_format"),
    ("", "diff_format"),
])
def test_malformed_or_forbidden_diffs_are_rejected(tmp_path, diff, reason):
    """路径穿越、绝对路径、改名、模式、二进制、新增文件和坏计数全部拒绝。"""
    workspace = make_practice(tmp_path, prepare=False)
    result = validate(workspace, diff)
    assert result.passed is False
    assert result.patch_id is None
    assert result.checks[0].name == reason or any(item.name == reason and not item.passed for item in result.checks)


def test_context_conflict_is_rejected_before_apply(tmp_path):
    """差异声称删除的旧行与固定提交不一致，git apply --check 必须阻断。"""
    workspace = make_practice(tmp_path, prepare=False)
    conflict = CORRECT_DIFF.replace("-    return 0", "-    return 1")
    result = validate(workspace, conflict)
    assert result.passed is False
    check = next(item for item in result.checks if not item.passed)
    assert check.name == "apply_check"
    assert workspace.original_page() == PAGE_SOURCE


def test_target_range_mismatch_is_rejected(tmp_path):
    """限定名和行号都来自服务端确认；偏移一行即拒绝而不猜测近似函数。"""
    workspace = make_practice(tmp_path, prepare=False)
    target = workspace.target.model_copy(update={"line_end": 1})
    with workspace.connect() as db:
        result = validate_patch(workspace.snapshot, [PAGE_PATH], target, CORRECT_DIFF, runtime=workspace.runtime, db=db)
    assert result.passed is False
    check = next(item for item in result.checks if not item.passed)
    assert check.name == "target_before"


@pytest.mark.parametrize("exit_code", [130, 3221225786])
@pytest.mark.parametrize("operation", ["status", "--check"])
def test_interrupted_git_rechecks_original_patch(tmp_path, monkeypatch, exit_code, operation):
    """模拟一次控制台中断，第二次必须在新副本中完整检查同一补丁。"""
    from subprocess import CompletedProcess
    from app.runner import validation

    workspace = make_practice(tmp_path, prepare=False)
    original = validation.run_git
    directories = []

    def interrupted(path, args, **kwargs):
        if operation in args and "apply" not in args:
            directories.append(path)
            if len(directories) == 1:
                return CompletedProcess(args, exit_code, b"", b"")
        return original(path, args, **kwargs)

    monkeypatch.setattr(validation, "run_git", interrupted)
    result = validate(workspace, CORRECT_DIFF)
    assert result.passed
    assert len(directories) == 2 and directories[0] != directories[1]
    assert not any(path.exists() for path in directories)
    assert workspace.original_page() == PAGE_SOURCE
