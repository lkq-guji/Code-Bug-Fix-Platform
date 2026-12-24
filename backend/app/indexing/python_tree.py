"""按选定提交的原始内容解析 Python，整个过程不导入或执行目标仓库。"""

import io
import tokenize
from codecs import BOM_UTF8

import tree_sitter_python
from tree_sitter import Language, Parser

from app.domain.workspace import Definition

# 语法语言可共享，解析器在一次文件分析中私有，避免并发请求共用游标。
PYTHON = Language(tree_sitter_python.language())
IMPORTS = {"import_statement", "import_from_statement", "future_import_statement"}


def decode_source(source: bytes, *, python: bool) -> tuple[str, str] | None:
    """尊重 Python 编码声明和 BOM。无法可靠转换或包含 NUL 的文件不允许预览。"""
    if b"\0" in source:
        return None
    try:
        # Python 按首两行声明解码，普通配置只接受 UTF-8，准确标注是否有 BOM。
        encoding = "utf-8-sig" if source.startswith(BOM_UTF8) else "utf-8"
        if python:
            encoding = tokenize.detect_encoding(io.BytesIO(source).readline)[0]
        text = source.decode(encoding)
        # 某些编码可解出孤立代理码或空字符，无法安全送入语法树和 JSON。
        if "\0" in text:
            return None
        text.encode("utf-8")
        return text, encoding
    except (SyntaxError, LookupError, UnicodeError, ValueError):
        return None


def structure(source: str) -> tuple[list[Definition], str | None]:
    """使用 UTF-8 语法树取限定名和定义行。行从 1 开始，区间含首尾。"""
    # 仅规范化解析副本，确保 CR、CRLF 和 LF 三种换行与前端行号一致。响应保留原文。
    normalized = source.replace("\r\n", "\n").replace("\r", "\n")
    tree = Parser(PYTHON).parse(normalized.encode("utf-8"))
    result: list[Definition] = []
    error = None  # 首个语法错误足以标识失败文件，仍展示其余可辨认定义。
    stack = [(tree.root_node, "", "")]  # 节点、上层限定名、上层定义类型
    while stack:
        node, parent, parent_kind = stack.pop()
        start, end = node.start_point.row + 1, node.end_point.row + 1
        if not error and (node.is_missing or node.is_error):
            error = f"第 {start} 行附近的 Python 语法不完整"
        if node.type in IMPORTS:
            # 导入只展示静态语句，不据此猜测跨文件的调用关系。
            name = " ".join(node.text.decode("utf-8").split())
            result.append(Definition(
                kind="import", name=name, qualified_name=name,
                line_start=start, line_end=end, definition_line=start,
            ))
            continue
        if node.type in ("function_definition", "class_definition"):
            identifier = node.child_by_field_name("name")
            if identifier and not identifier.is_missing:
                name = identifier.text.decode("utf-8")
                parent = f"{parent}.{name}" if parent else name
                if node.type == "class_definition":
                    parent_kind = "class"
                else:
                    parent_kind = "method" if parent_kind == "class" else "function"
                # 结构范围包含装饰器，用户跳转时仍把实际 def 或 class 放在焦点行。
                wrapper = node.parent
                first = wrapper.start_point.row + 1 if wrapper.type == "decorated_definition" else start
                result.append(Definition(
                    kind=parent_kind, name=name, qualified_name=parent,
                    line_start=first, line_end=end, definition_line=start,
                ))
        # 反向压栈使结果保持原文顺序，嵌套函数继承外层名称。
        stack.extend((child, parent, parent_kind) for child in reversed(node.children)
                     if child.is_named or child.is_missing)
    if tree.root_node.has_error and not error:
        error = "Python 语法解析不完整"
    return result, error
