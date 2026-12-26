"""独立于检索与生成，按固定源码版本核对符号引用。"""

import sqlite3

from app.domain.evaluation import Metric

# 在 TiTiler 的 utils、dependencies 和 factory 中逐处核对的调用点。
# 507a96c 只增加了回归测试，生产模块与 26a4b45 相同。
REVISIONS = {
    "26a4b4537b0b4c365a9fa4a70a2f19ea0dde71fe",
    "507a96cec8ae16be42a1dacdc77400736ca54299",
}
MODULE = "src/titiler/core/titiler/core"
# 调用文件、调用行、目标文件、定义行、函数名、引用类型。
# factory.py:346 的可替换回调只核验默认绑定及动态标记。
LABELS = (
    ("utils", [111], "utils", 29, "rescale_array", "call"),
    ("utils", [187, 199], "utils", 156, "get_dependency_query_params", "call"),
    ("dependencies", [237, 254, 310], "dependencies", 165, "parse_asset_indexes", "call"),
    ("dependencies", [313], "dependencies", 175, "parse_asset_expression", "call"),
    ("dependencies", [780], "utils", 241, "accept_media_type", "call"),
    ("factory", [446, 1686, 1943], "utils", 134, "bounds_to_geometry", "call"),
    ("factory", [684, 846, 2149, 2202, 2326, 2376, 2504, 2593], "utils", 241, "accept_media_type", "call"),
    ("factory", [689, 851, 2154, 2207, 2331, 2381, 2509, 2616], "utils", 345, "create_html_response", "call"),
    ("factory", [955, 1368, 1440, 1508, 1594], "utils", 59, "render_image", "dynamic"),
)


def reference_accuracy(db: sqlite3.Connection, suite_id: str) -> Metric:
    """每个冻结索引只计一次。漏报、误报和重复预测均不能算作正确。"""
    indexes = db.execute("""
        SELECT DISTINCT i.index_id, i.module, r.revision FROM suite_cases c
        JOIN tasks t ON t.task_id=c.task_id JOIN indexes_registry i ON i.index_id=t.index_id
        JOIN repositories r ON r.repo_id=i.repo_id WHERE c.suite_id=?
    """, (suite_id,)).fetchall()
    expected = {
        (f"{MODULE}/{src}.py", line):
        (f"{MODULE}/{dest}.py", start, f"{MODULE.replace('/', '.')}.{dest}.{name}", kind)
        for src, lines, dest, start, name, kind in LABELS for line in lines
    }
    correct = total = 0
    for index, module, revision in indexes:
        if module != MODULE or revision not in REVISIONS:
            continue
        predictions = {}
        for path, line, *target in db.execute("""
            SELECT a.path, r.line, b.path, b.line_start, b.qualified_name, r.kind
            FROM refs r JOIN symbols a ON a.symbol_id=r.caller
            LEFT JOIN symbols b ON b.symbol_id=r.callee AND b.index_id=a.index_id
            WHERE a.index_id=?
        """, (index,)):
            predictions.setdefault((path, line), []).append(tuple(target))
        correct += sum(predictions.get(site) == [target] for site, target in expected.items())
        total += len(expected)
    if not total:
        return Metric(numerator=0, denominator=0, reason="当前版本与模块缺少独立引用标注")
    return Metric(numerator=correct, denominator=total,
                  reason="TiTiler 核心模块每个已标注索引 27 处直接调用、5 处默认回调，核对目标文件、定义行、限定名及引用类型")
