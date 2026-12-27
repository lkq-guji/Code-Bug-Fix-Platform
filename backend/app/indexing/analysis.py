"""按冻结模块建立独立的分析视图，不改动正式索引状态、任务表或目标工作区。"""

import ast
import logging
import re
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
from pathlib import PurePosixPath
from threading import RLock

import jedi
import networkx as nx
from rank_bm25 import BM25Okapi

from app.domain.analysis import AnalysisQuery, AnalysisResult, Call, Match, Position
from app.indexing import vectors
from app.indexing.python_tree import structure

# Jedi 缓存和本地模型在当前进程共享。锁内不占用 SQLite 写事务。
_LOCK = RLock()
LOG = logging.getLogger(__name__)


@dataclass
class Symbol:
    """一条定义对应一个限定名与闭合行区间，保留含装饰器的源码切片。"""

    position: Position
    start: int
    end: int
    text: str
    chunks: list[str]


def split_blocks(code: list[str], start: int, node: ast.AST | None) -> list[str]:
    """优先在语句边界切片，长语句按行续分。类和外层函数避免重复收录整个子定义。"""
    if not node or not node.body:
        return ["\n".join(code)[:480]]
    head = node.body[0].lineno - start
    chunks = []
    buffer = ""
    for statement in node.body:
        if isinstance(statement, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        block = "\n".join(code[statement.lineno - start:statement.end_lineno - start + 1])
        if buffer and len(buffer) + len(block) > 320:
            chunks.append(buffer)
            buffer = ""
        for line in block.splitlines():
            if len(buffer) + len(line) > 380 and buffer:
                chunks.append(buffer)
                buffer = ""
            buffer += line.strip()[:380] + "\n"
    if buffer:
        chunks.append(buffer)
    header = "\n".join(code[:head])[:180]
    return [header + "\n" + block for block in chunks or [""]]


# 仅按通用技术术语补充英文检索词，避免把整条中文描述当成英文标识符。
VOCAB = {"平均": "average mean avg", "均分": "average mean avg", "总分": "total",
         "成绩": "score grade", "出勤": "attendance", "奖学金": "scholarship",
         "资格": "eligibility eligible", "审核": "check review", "不及格": "failed",
         "计算": "calculate compute", "统计": "statistics", "折扣": "discount",
         "金额": "amount", "价格": "price", "数量": "count", "分数": "score",
         "登录": "login", "密码": "password", "用户": "user", "搜索": "search",
         "输出": "output print", "渲染": "render", "删除": "delete remove",
         "分页": "pagination page", "翻页": "page pagination", "页码": "page number",
         "偏移": "offset", "图像": "image", "图片": "image", "切片": "tile",
         "颜色映射": "colormap", "格式": "format", "透明": "alpha mask", "转换": "convert dtype", "导出": "output",
         "排序": "sort", "筛选": "filter", "超时": "timeout", "请求": "request",
         "文件": "file", "缓存": "cache", "日期": "date", "异常": "error"}


def terms(text: str) -> list[str]:
    """同时匹配完整标识符、蛇形和驼峰分词以及中文相邻双字。"""
    result = []
    for word in re.findall(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]+", text):
        if word.isascii():
            result.append(word.lower())
            parts = re.sub(r"([a-z])([A-Z])", r"\1 \2", word).replace("_", " ").lower().split()
            if len(parts) > 1:
                result.extend(parts)
        else:
            result.extend(word[i:i + 2] for i in range(max(1, len(word) - 1)))
    return result


def module_name(path: str) -> str:
    """包初始化文件使用包名，其他文件保留完整模块路径。"""
    return PurePosixPath(path).with_suffix("").as_posix().replace("/", ".").removesuffix(".__init__")


def imports(tree: ast.Module, path: str) -> dict[str, str]:
    """仅将模块顶层的明确导入作为静态绑定，保留相对导入的包层级。"""
    package = path.split("/")[:-1]
    aliases = {}
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                first = alias.name.split(".")[0]
                aliases[alias.asname or first] = alias.name if alias.asname else first
        elif isinstance(node, ast.ImportFrom):
            base = package[:len(package) - node.level + 1] if node.level else []
            for alias in node.names:
                parts = [*base, node.module or "", alias.name]
                aliases[alias.asname or alias.name] = ".".join(filter(None, parts))
    return aliases


class Map:
    """节点为符号，平行边保留同一调用者在不同位置的调用。"""

    def __init__(self, key: str, sources: tuple[tuple[str, str, str], ...]):
        self.key = key
        self.symbols: dict[str, Symbol] = {}
        self.functions: set[str] = set()
        self.graph = nx.MultiDiGraph()
        self.failed: list[str] = []
        self.by_name = defaultdict(list)
        self.by_path = defaultdict(list)
        trees = {}
        # 第一遍收录全部定义，第二遍连接调用，不依赖文件遍历顺序。
        for path, file_id, text in sources:
            definitions, error = structure(text)
            if error:
                self.failed.append(f"{path} · {error}")
                continue
            try:
                tree = ast.parse(text)
            except (SyntaxError, ValueError, RecursionError):
                self.failed.append(f"{path} · Python 语法无法解析")
                continue
            trees[path] = (file_id, tree, text)
            lines = text.split("\n")
            blocks = {n.lineno: n for n in ast.walk(tree)
                      if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}
            for item in definitions:
                if item.kind == "import":
                    continue
                name = item.qualified_name
                uid = sha256(f"{key}\0{path}\0{name}\0{item.line_start}".encode()).hexdigest()[:32]
                pos = Position(file_id=file_id, path=path, name=name, line=item.definition_line)
                code = lines[item.line_start - 1:item.line_end]
                chunks = split_blocks(code, item.line_start, blocks.get(item.definition_line))
                self.symbols[uid] = Symbol(pos, item.line_start, item.line_end, "\n".join(code), chunks)
                if item.kind in {"method", "function"}:
                    self.functions.add(uid)
                self.by_name[item.name].append(uid)
                self.by_path[path].append(uid)
                self.graph.add_node(uid)
        for path, (file_id, tree, text) in trees.items():
            self.link(path, file_id, tree, text)
        self.ids = list(self.symbols)
        # 短定义和长函数一视同仁，完整正文参与 BM25，签名及说明优先送入多语模型。
        self.passages = {f"{i}:{n}": f"{s.position.name} {block}" for i, s in self.symbols.items()
                         for n, block in enumerate(s.chunks)}
        corpus = [terms(s.position.name + " " + " ".join(s.chunks)) or ["_"] for s in self.symbols.values()]
        self.bm = BM25Okapi(corpus) if self.ids else None

    def enclosing(self, path: str, line: int) -> str | None:
        """嵌套函数以最小包含区间为准。"""
        return next((i for i in reversed(self.by_path[path])
                     if self.symbols[i].start <= line <= self.symbols[i].end), None)

    def link(self, path: str, file_id: str, tree: ast.Module, text: str):
        """用 Jedi 的局部绑定位置排除参数遮蔽，AST 复核导入与调用，绝不导入被测模块。"""
        aliases = imports(tree, path)
        script = jedi.Script(code=text)
        # 只查询当前文本，不让语言服务沿导入跳到开发机的其他已安装包。
        bindings = {(n.line, n.column): n for n in script.get_names(all_scopes=True, references=True,
                                                                    definitions=False)}
        lines = text.split("\n")
        module = "module:" + file_id
        self.graph.add_node(module, position=Position(file_id=file_id, path=path, name="<module>", line=1))
        # 类属性可能在运行时被替换。默认回调只作为待复核线索。
        defaults = {}
        for owner_node in tree.body:
            if isinstance(owner_node, ast.ClassDef):
                for field in owner_node.body:
                    if (isinstance(field, ast.AnnAssign) and isinstance(field.target, ast.Name)
                            and isinstance(field.value, ast.Name)):
                        defaults[owner_node.name, field.target.id] = field.value.id
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            fn = node.func
            if not isinstance(fn, (ast.Name, ast.Attribute)):
                continue
            target = None
            uncertain = False
            if isinstance(fn, ast.Name):
                # AST 的列是 UTF-8 字节，Jedi 的列按字符计数。
                col = len(lines[fn.lineno - 1].encode()[:fn.col_offset].decode())
                ref = bindings.get((fn.lineno, col))
                found = ref.goto(follow_imports=False) if ref else []
                if len(found) == 1 and found[0].type in ("function", "class"):
                    target = next((i for i in self.by_path[path]
                                   if self.symbols[i].position.line == found[0].line
                                   and self.symbols[i].position.name.split(".")[-1] == fn.id), None)
                elif fn.id in aliases and len(found) == 1 and found[0].type == "module":
                    target = self.resolve(aliases[fn.id])
            elif isinstance(fn.value, ast.Name) and fn.value.id in aliases:
                col = len(lines[fn.lineno - 1].encode()[:fn.col_offset].decode())
                ref = bindings.get((fn.lineno, col))
                found = ref.goto(follow_imports=False) if ref else []
                if len(found) == 1 and found[0].type == "module":
                    target = self.resolve(aliases[fn.value.id] + "." + fn.attr)
            elif isinstance(fn.value, ast.Name) and fn.value.id in {"self", "cls"}:
                # 未知对象的方法名不能作为归属依据。只追踪本类方法和明确声明的默认回调。
                uncertain = True
                enclosing = self.enclosing(path, fn.lineno)
                if enclosing:
                    owner = self.symbols[enclosing].position.name.split(".")[0]
                    default = defaults.get((owner, fn.attr))
                    if default:
                        target = self.resolve(aliases.get(default, module_name(path) + "." + default))
                    else:
                        target = self.resolve(f"{module_name(path)}.{owner}.{fn.attr}")
            if target:
                caller = self.enclosing(path, fn.lineno) or module
                self.graph.add_edge(caller, target, line=fn.lineno, column=fn.col_offset, uncertain=uncertain)

    def resolve(self, dotted: str) -> str | None:
        """路径必须按完整的包段匹配，同名且不能唯一确定时不建立确认边。"""
        matches = []
        for uid in self.by_name.get(dotted.split(".")[-1], []):
            pos = self.symbols[uid].position
            fullname = module_name(pos.path) + "." + pos.name
            if fullname == dotted or fullname.endswith("." + dotted):
                matches.append(uid)
        return matches[0] if len(matches) == 1 else None

    def result(self, uid: str, keywords: set[str] | None = None, **rank) -> Match:
        """入边跳到调用点，出边跳往被调函数定义。"""
        item = self.symbols[uid]
        callers, callees = [], []
        for src, _, edge in self.graph.in_edges(uid, data=True):
            pos = self.symbols[src].position if src in self.symbols else self.graph.nodes[src]["position"]
            callers.append(Call(**pos.model_dump(exclude={"line"}), **edge))
        for _, dest, edge in self.graph.out_edges(uid, data=True):
            pos = self.symbols[dest].position
            callees.append(Call(**pos.model_dump(), column=edge["column"], uncertain=edge["uncertain"]))
        # 选取命中不同查询词最多的连续六行，避免长签名挤掉真正的分支证据。
        lines = item.text.split("\n")
        start, matched = 0, set()
        if keywords:
            hits = [set(terms(line)) & keywords for line in lines]
            for offset in range(len(lines)):
                words = set().union(*hits[offset:offset + 6])
                if len(words) > len(matched):
                    start, matched = offset, words
        snippet = "\n".join(lines[start:start + 6])[:900]
        return Match(**item.position.model_dump(), start=item.start, end=item.end, symbol_id=uid,
                     snippet=snippet, evidence_line=item.start + start,
                     matched=sorted(matched.intersection(terms(snippet)))[:10],
                     callers=callers, callees=callees, **rank)

    def frames(self, stack: str) -> set[str]:
        """只匹配唯一的仓库相对路径后缀，忽略外部依赖与无法识别的栈帧。"""
        hits = set()
        for raw, number in re.findall(r'([^\n"]+?\.py)(?:"?,\s*line\s+|:)(\d{1,8})', stack.replace("\\", "/")):
            frame = raw.strip()
            paths = [p for p in self.by_path if frame == p or frame.endswith("/" + p)]
            if len(paths) == 1 and (uid := self.enclosing(paths[0], int(number))):
                hits.add(uid)
        return hits

    def search(self, body: AnalysisQuery) -> AnalysisResult:
        """符号列表按路径分页，定位按两路前 20 名倒数排名融合，展示前三名。"""
        uncertain = sum(edge["uncertain"] for _, _, edge in self.graph.edges(data=True))
        meta = dict(definitions=len(self.ids), calls=self.graph.number_of_edges() - uncertain,
                    uncertain=uncertain, failed=self.failed)
        if body.mode == "symbols":
            query = body.query.strip().casefold()
            ids = [i for i, s in self.symbols.items()
                   if query in s.position.name.casefold() or query in s.position.path.casefold()]
            return AnalysisResult(**meta, route="symbols", total=len(ids),
                                  results=[self.result(i) for i in ids[body.offset:body.offset + 30]])
        text = (body.query.strip() + " " + body.expected.strip()).strip()
        frames = self.frames(body.stack)
        lexical, semantic, tokens = {}, {}, []
        if self.bm:
            expansion = " ".join(value for phrase, value in VOCAB.items() if phrase in text)
            tokens = list(dict.fromkeys(terms(text + " " + expansion)))
            scores = self.bm.get_scores(tokens)
            # 小语料的逆文档频率可能为零或负数，命中判断以词频为准。
            candidates = [n for n, counts in enumerate(self.bm.doc_freqs) if any(t in counts for t in tokens)]
            order = sorted(candidates, key=lambda n: -scores[n])[:20]
            lexical = {self.ids[n]: r for r, n in enumerate(order, 1)}
            try:
                hits = vectors.nearest(self.key, self.passages, text + " " + expansion)
                semantic = {i: r for r, i in enumerate(hits, 1)}
            except Exception as exc:
                # 缺少依赖、模型或向量库故障时保留词项结果，日志不包含问题与代码。
                LOG.warning("向量检索不可用，已切换 BM25：%s", type(exc).__name__)
        scores = {i: sum(1 / (60 + ranks[i]) for ranks in (lexical, semantic) if i in ranks)
                  for i in (lexical.keys() | semantic.keys() | frames) & self.functions}
        order = sorted(scores, key=lambda i: (i not in frames, -scores[i],
                                              self.symbols[i].position.path, self.symbols[i].start))
        return AnalysisResult(**meta, route="hybrid" if semantic else "bm25", total=len(order),
                              results=[self.result(i, set(tokens), lexical=lexical.get(i), semantic=semantic.get(i),
                                                   score=scores[i], frame=i in frames) for i in order[:3]])


@lru_cache(maxsize=2)
def build(key: str, sources: tuple[tuple[str, str, str], ...]) -> Map:
    """缓存仅保留最近两个模块，键包含范围及真实源码版本。"""
    return Map(key, sources)


def module_map(index_id: str, documents) -> Map:
    """调用前由工作区服务重新检查登录、授权目录、配置和许可清单。"""
    sources = tuple((doc.info.path, doc.info.file_id, doc.text.replace("\r\n", "\n").replace("\r", "\n"))
                    for doc in documents if doc.info.access == "source")
    with _LOCK:
        return build(index_id, sources)


def analyze(index_id: str, documents, query: AnalysisQuery) -> AnalysisResult:
    with _LOCK:
        return module_map(index_id, documents).search(query)
