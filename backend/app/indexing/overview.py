"""从同一份快照构建导览和静态线索，不导入仓库代码。"""
import ast
import re

from app.indexing.analysis import module_map


def summary(node):
    first = (ast.get_docstring(node) or "").split("\n")[0]
    return re.sub(r"^成员\s*[A-Z]\s*[:：]\s*", "", first)[:160]


def warning(node):
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        if any(isinstance(v, (ast.Dict, ast.List, ast.Set)) for v in node.args.defaults + node.args.kw_defaults):
            return "默认参数是可变容器，多次调用可能共用上一次的数据", "不同调用之间的数据应相互独立"
    if isinstance(node, ast.ExceptHandler) and len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
        if node.type is None or isinstance(node.type, ast.Name) and node.type.id in {"Exception", "BaseException"}:
            return "这里忽略了所有捕获的异常，可能掩盖失败", "只处理预期异常，让其他错误可追踪"
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod)):
        if isinstance(node.right, ast.Constant) and node.right.value == 0:
            return "除数为零，执行到这里时可能报错", "避免除以零并明确异常输入的处理方式"
    if isinstance(node, ast.Compare):
        for op, right in zip(node.ops, node.comparators):
            if isinstance(op, (ast.Is, ast.IsNot)) and isinstance(right, ast.Constant) and type(right.value) in (int, str, float):
                return "用对象身份比较数值或字符串，结果可能不稳定", "按值比较相等性"


def explain(fn):
    """从函数自身提取参数、分支、返回和副作用，排除内部函数。"""
    args = fn.args
    inputs = [a.arg for a in [*args.posonlyargs, *args.args, *args.kwonlyargs] if a.arg not in {"self","cls"}]
    if args.vararg:
        inputs.append("*"+args.vararg.arg)
    if args.kwarg:
        inputs.append("**"+args.kwarg.arg)
    actions = {}
    results = []
    titles, sections, files = [], [], []
    names = {"print":"输出文本", "save":"保存结果", "write":"写入内容", "write_text":"写入文本",
             "append":"追加数据", "add_heading":"插入标题", "add_note":"添加说明", "new_document":"创建文档",
             "add_title":"添加标题", "add_table":"生成表格", "add_paragraph":"添加段落", "output":"输出结果",
             "render":"渲染内容", "commit":"提交事务", "execute":"执行语句"}
    def visit(n):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            return
        label = ""
        if isinstance(n, ast.If):
            label = "判断 " + ast.unparse(n.test)[:75]
        elif isinstance(n, (ast.For, ast.AsyncFor)):
            label = "遍历 " + ast.unparse(n.iter)[:60]
        elif isinstance(n, ast.Raise) and n.exc:
            label = "抛出 " + ast.unparse(n.exc).split("(")[0][:60]
        elif isinstance(n, (ast.Return, ast.Yield)) and n.value:
            results.append(ast.unparse(n.value)[:85])
        elif isinstance(n, ast.Call):
            ident = getattr(n.func, "id", getattr(n.func, "attr", ""))
            label = names.get(ident, "")
            if ident in {"add_title", "add_heading"}:
                value = next((a.value for a in n.args if isinstance(a, ast.Constant) and isinstance(a.value, str)), "")
                if value:
                    (titles if ident == "add_title" else sections).append(value[:60])
            if ident in {"save", "save_document", "write_text", "write_bytes"} and n.args:
                files.append(ast.unparse(n.args[-1] if ident=="save_document" else n.args[0])[:100])
                label = "保存文件"
        if label:
            actions.setdefault(label, []).append(n.lineno)
        for child in ast.iter_child_nodes(n):
            visit(child)
    for stmt in fn.body:
        visit(stmt)
    purpose = ("生成《"+titles[0]+"》" if titles else "")
    if sections and purpose:
        purpose += "，包含" + "、".join(sections[:4])
    return dict(purpose=purpose, files=files[:3], inputs=inputs, outputs=list(dict.fromkeys(results))[:4],
                steps=[dict(label=k, line=v[0], count=len(v)) for k,v in actions.items()][:10])


def overview(index_id, documents):
    graph = module_map(index_id, documents)
    files, findings = [], []
    for doc in documents:
        if doc.info.access != "source":
            continue
        path = doc.info.path
        location = dict(path=path, file_id=doc.info.file_id)
        try:
            tree = ast.parse(doc.text)
        except (SyntaxError, ValueError, RecursionError) as exc:
            findings.append(dict(**location, line=getattr(exc, "lineno", 1) or 1, name="",
                                 issue="无法解析 Python 代码", expected="检查语法和 Python 版本"))
            continue
        docs = {}
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                docs[node.lineno] = node
            problem = warning(node)
            if problem:
                uid = graph.enclosing(path, node.lineno)
                name = graph.symbols[uid].position.name if uid else ""
                findings.append(dict(**location, line=node.lineno, name=name, issue=problem[0], expected=problem[1]))
        functions = []
        for uid in graph.by_path[path]:
            if uid not in graph.functions:
                continue
            pos = graph.symbols[uid].position
            links = []
            for outgoing, edges in [(False, graph.graph.in_edges(uid, data=True)),
                                    (True, graph.graph.out_edges(uid, data=True))]:
                for src, dest, edge in edges:
                    other = dest if outgoing else src
                    if other in graph.symbols:
                        links.append(dict(**graph.symbols[other].position.model_dump(), outgoing=outgoing,
                                          uncertain=edge["uncertain"], site=edge["line"]))
            functions.append(dict(name=pos.name, line=pos.line, description=summary(docs[pos.line]) if pos.line in docs else "",
                                  links=links, **(explain(docs[pos.line]) if pos.line in docs else dict(inputs=[],outputs=[],steps=[]))))
        functions.sort(key=lambda item: -len(item["links"]))
        files.append(dict(**location, description=summary(tree), functions=functions))
    files.sort(key=lambda f: -sum(len(fn["links"]) for fn in f["functions"]))
    return dict(files=files, findings=findings, errors=graph.failed)


def failure_hints(documents, nodes, names):
    """只给出失败测试直接调用且在模块中存在的名称，不能由此断定责任函数。"""
    files = {doc.info.path: doc.text for doc in documents if doc.info.access == "readonly"}
    return called_functions(files, nodes, names)


def called_functions(files, nodes, names=None):
    parsed = {}
    hints = {}
    for item in nodes:
        if item["outcome"] not in {"failed", "error"}:
            continue
        key = item["node_id"]
        path, *parts = key.split("[", 1)[0].split("::")
        if not parts:
            continue
        if path == "test_platform_generated.py" and path not in files:
            name = parts[-1].removeprefix("test_").removeprefix("example_").rsplit("_", 1)[0]
            if names and name in names:
                hints[key] = [name]
            continue
        if path not in files:
            continue
        if path not in parsed:
            try:
                parsed[path] = [n for n in ast.walk(ast.parse(files[path]))
                                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
            except (ValueError, SyntaxError, RecursionError):
                parsed[path] = []
        functions = [n for n in parsed[path] if n.name == parts[-1]]
        if len(functions) != 1:
            continue
        called = [n.func for n in ast.walk(functions[0]) if isinstance(n, ast.Call)]
        matches = {f.id for f in called if isinstance(f, ast.Name)}
        matches.update(f.attr for f in called if isinstance(f, ast.Attribute))
        if names is None:
            hints[key] = sorted(matches)
        elif names & matches:
            hints[key] = sorted(names & matches)[:8]
    return hints


def symptom_evidence(query, keys, name, path, fn, hits):
    """优先匹配执行逻辑。文档和工具仍可用明确的函数名查找。"""
    from app.indexing.analysis import terms
    names = set(terms(name))
    direct = names & keys
    score = 7 * len(direct) + min(8, len(hits))
    evidence = []
    if direct:
        evidence.append("函数名匹配 " + "、".join(sorted(direct)[:3]))
    if keys & {"average", "avg", "mean"} and not re.search(r"资格|审核|奖学金", query):
        if any(isinstance(node, ast.Div) for node in ast.walk(fn)):
            score += 9
            evidence.append("包含除法运算")
            if names & {"average", "avg", "mean"}:
                score += 8
    # 判断分支里的相关变量比说明文字或输出字符串更能反映业务条件。
    if hits and re.search(r"资格|审核|通过|拒绝|不符合|达到|超过|低于|高于|边界|大于|小于", query):
        compared = {term for node in ast.walk(fn) if isinstance(node, ast.Compare)
                    for var in ast.walk(node) if isinstance(var, ast.Name)
                    for term in terms(var.id)}
        overlap = compared & keys - {"none", "true", "false"}
        if overlap:
            score += 12
            evidence.append("比较条件涉及 " + "、".join(sorted(overlap)[:3]))
    if "alpha" in keys and "image" in keys and "image" in names and hits & {"mask", "alpha"}:
        score += 8
        evidence.append("处理图像及透明度相关字段")
    if re.search(r"(^|/)(docs?|examples?|tools|scripts|samples?)/", path.lower()) and not re.search(
            r"文档|脚本|示例|工具|\bdocs?\b", query.lower()):
        score -= 15
    return score, " · ".join(evidence) or "源码匹配 " + "、".join(sorted(hits)[:4])


def discover(service, repo_id, query):
    """检索已提交的生产代码。只返回路径和定位证据，不授予写权限。"""
    from app.indexing import scope, snapshot
    from app.indexing.analysis import terms, VOCAB
    from pathlib import PurePosixPath
    repo = service.repository(repo_id)
    folder = service.location(repo)
    tree = snapshot.list_tree(folder, repo.revision)
    sources = [e for e in tree if scope.classification(e)[0] == "source"]
    chosen, size = [], 0
    for entry in sources:
        if size + entry.size > 32*1024*1024 or len(chosen) >= 2000:
            break
        chosen.append(entry)
        size += entry.size
    keys = set(terms(query+" "+" ".join(v for k,v in VOCAB.items() if k in query)))
    # 数字描述可提示平均值问题，例如总数与两个不同商对应相邻整数分母。
    numbers = [float(x) for x in re.findall(r"(?<![\d.])\d{1,9}(?:\.\d{1,6})?(?![\d.])", query)]
    if len(numbers) == 3 and min(numbers) > 0:
        total, actual, expected = numbers
        a, b = round(total / actual), round(total / expected)
        if min(a, b) > 0 and abs(a-b) == 1 and abs(total/a-actual) <= .005 and abs(total/b-expected) <= .005:
            keys.update(("average", "mean", "avg"))
    keys.discard("_")
    identifiers = set(re.findall(r"[a-zA-Z_][a-zA-Z0-9_]*", query.lower()))
    # 失败用例可能跨目录调用生产函数。在只读测试内提取直接调用，禁止将测试列为修复目标。
    test_ids = re.findall(r"[\w./-]+\.py::[\w:]+", query)
    tests = [e for e in tree if scope.classification(e)[0] == "readonly" and
             any(t.startswith(e.path + "::") for t in test_ids)][:5]
    calls = set()
    if tests:
        files = {p: b.decode("utf8", "replace") for p, b in snapshot.blobs(folder, tests).items()}
        nodes = [{"node_id": t, "outcome": "failed"} for t in test_ids]
        calls = {name.lower() for group in called_functions(files, nodes).values() for name in group}
    matches, skipped, count = [], len(sources)-len(chosen), 0
    for path, raw in snapshot.blobs(folder, chosen).items():
        try:
            tree = ast.parse(raw)
        except (SyntaxError, ValueError, RecursionError):
            skipped += 1
            continue
        count += 1
        lines = raw.splitlines()
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            name = fn.name.lower()
            exact = name in identifiers
            hits = keys & set(terms(b"\n".join(lines[fn.lineno-1:fn.end_lineno])[:24000].decode("utf8","ignore")))
            if not hits and not exact and name not in calls:
                continue
            score, evidence = symptom_evidence(query, keys, name, path, fn, hits)
            if name in calls:
                score += 20
                evidence = "失败用例调用同名函数 " + fn.name
            score += 1000 * exact
            matches.append(dict(module=str(PurePosixPath(path).parent), path=path, name=fn.name, line=fn.lineno,
                                score=score, evidence=evidence, exact=exact, hits=sorted(hits)[:8]))
    matches.sort(key=lambda m: -m["score"])
    return dict(scanned=count, skipped=skipped, matches=matches[:6])
