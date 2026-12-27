"""仅在新建的工作树内准备检查，修复前后均从未打补丁的版本生成。"""
import ast
import json
import re
from pathlib import PurePosixPath

from app.indexing import scope, snapshot
from app.runner.errors import RunnerError


def boundaries(path, content):
    module = PurePosixPath(path.removeprefix("src/")).with_suffix("").parts
    if not all(part.isidentifier() for part in module):
        return
    try:
        tree = ast.parse(content)
    except (SyntaxError, ValueError, RecursionError):
        return
    for fn in tree.body:
        if not isinstance(fn, ast.FunctionDef) or not fn.name.startswith("validate_"):
            continue
        args = fn.args
        if (len(args.args + args.posonlyargs) != 1 or args.kwonlyargs or fn.decorator_list
                or not isinstance(fn.returns, ast.Name) or fn.returns.id != "int"):
            continue
        ranges = re.findall(r"(?<![-.\d])(\d{1,8})\s*[～~至]\s*(\d{1,8})(?![.\d])", ast.get_docstring(fn) or "")
        if len(ranges) == 1:
            low, high = map(int, ranges[0])
            if low < high:
                yield ".".join(module), fn.name, low, high


def examples(path, content):
    """仅接受函数自身的字面量调用和期望值，不执行文档中的表达式。"""
    parts = PurePosixPath(path.removeprefix("src/")).with_suffix("").parts
    if not all(part.isidentifier() for part in parts):
        return
    try:
        tree = ast.parse(content)
    except (SyntaxError, ValueError, RecursionError):
        return
    for fn in tree.body:
        if not isinstance(fn, ast.FunctionDef) or fn.decorator_list:
            continue
        doc = (ast.get_docstring(fn) or "")[:4096]
        cases = []
        for line, expected in re.findall(r"(?m)^\s*>>>[ \t]+([^\n]+)\n[ \t]*([^\n]+)", doc):
            try:
                call = ast.parse(line.strip(), mode="eval").body
                if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
                        and call.func.id == fn.name and not call.keywords):
                    continue
                args = tuple(ast.literal_eval(arg) for arg in call.args)
                value = ast.literal_eval(expected.strip())
                # JSON 限定可表达的类型，拒绝无穷值及集合等非基础对象。
                json.dumps([args, value], allow_nan=False)
            except (ValueError, TypeError, SyntaxError, RecursionError):
                continue
            cases.append((args, value))
        if cases:
            yield ".".join(parts), fn.name, cases[:10]


def prepare_profile(db, ref, repository, tree, name, profile, baseline=None):
    if name not in {"auto_checks", "auto_tests"}:
        return profile
    row = db.execute("SELECT module,allowed_paths FROM indexes_registry WHERE index_id=?", (ref.index_id,)).fetchone()
    if name == "auto_tests":
        files = [item.path for item in snapshot.list_tree(repository, ref.revision)
                 if scope.test_file(item.path) and scope.classification(item)[0] == "readonly"]
        module = PurePosixPath(row["module"])
        for parent in (module, *module.parents):
            near = [f for f in files if PurePosixPath(f).is_relative_to(parent)]
            if near:
                return profile.model_copy(update={"pytest_args": ("-q", *("./" + f for f in near))})
        raise RunnerError("NO_TESTS", "未找到可运行的项目测试")
    paths = json.loads(row["allowed_paths"])
    filename = "test_platform_generated.py"
    lines = ["import pytest", "import importlib", "from pathlib import Path",
             f"@pytest.mark.parametrize('path', {paths!r})",
             "def test_syntax(path):", "    compile(Path(path).read_bytes(), path, 'exec')"]
    try:
        for i, path in enumerate(paths):
            content = (tree / path).read_bytes()
            for module, fn, cases in examples(path, content):
                test = f"test_example_{fn}_{i}"
                if baseline is not None and not any(f"::{test}[" in n.node_id for n in baseline):
                    continue
                lines.extend([
                    f"@pytest.mark.parametrize('args,expected', {cases!r}, ids={list(map(str, range(len(cases))))!r})",
                    f"def {test}(args, expected):",
                    f"    check = getattr(importlib.import_module({module!r}), {fn!r})",
                    "    assert check(*args) == expected",
                ])
            for module, fn, low, high in boundaries(path, content):
                lines.extend([
                    f"@pytest.mark.parametrize('value,valid', {[(low, True), (high, True), (low-1, False), (high+1, False)]!r})",
                    f"def test_{fn}_{i}(value, valid):",
                    f"    check = getattr(importlib.import_module({module!r}), {fn!r})",
                    "    if valid:", "        assert check(value) == value",
                    "    else:", "        with pytest.raises(Exception) as error:", "            check(value)",
                    "        assert not isinstance(error.value, (ImportError, NameError, AttributeError, TypeError))",
                ])
        with (tree / filename).open("x", encoding="utf8") as out:
            out.write("\n".join(lines) + "\n")
    except OSError as exc:
        raise RunnerError("CHECK_SETUP_FAILED", "无法在临时副本创建辅助检查，未覆盖任何文件") from exc
    return profile.model_copy(update={"pytest_args": ("-q", filename)})
