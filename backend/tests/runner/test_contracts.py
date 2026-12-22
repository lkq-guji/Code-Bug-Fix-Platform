"""合成分页示例只检验数据交接，真实补丁执行留给验证模块。"""

import json
from hashlib import sha256
from pathlib import Path
from unittest import TestCase

from pydantic import ValidationError

from app.domain.evaluation import Metric, NodeComparison, RunDetail
from app.runner.contracts import (
    Baseline,
    BaselineNode,
    PatchCheck,
    Snapshot,
    TargetSymbol,
    ValidationResult,
)

# 仓库根目录下的示例只含可公开的问题描述与授权范围。
CASE_PATH = Path(__file__).resolve().parents[3] / "evaluation" / "cases" / "page.example.json"

# 人工差异只用来说明内容摘要和目标文件的关联，不依赖模型或 Git。
EXAMPLE_DIFF = """--- a/app/services/page.py
+++ b/app/services/page.py
@@ -1,2 +1,2 @@
 def offset(page, size):
-    return 0
+    return (page - 1) * size
"""


class RunnerContractTests(TestCase):
    """覆盖主流程与执行器之间易混淆的标识、结果和冻结清单。"""

    def test_patch_identity(self) -> None:
        """同一差异应携带快照、符号和内容摘要，失败项不能标注为通过。"""
        case = json.loads(CASE_PATH.read_text(encoding="utf-8"))
        snapshot = Snapshot.model_validate(case["snapshot"])
        target = TargetSymbol(
            symbol_id="symbol_example",
            path=case["allowed_paths"][0],
            qualified_name="app.services.page.offset",
            line_start=1,
            line_end=2,
        )
        # 模拟一条通过的检查记录，检查 JSON 往返后能否保留所有字段。
        result = ValidationResult(
            snapshot=snapshot,
            target_symbol=target,
            patch_id="patch_example",
            sha256=sha256(EXAMPLE_DIFF.encode("utf-8")).hexdigest(),
            passed=True,
            checks=(PatchCheck(name="scope", passed=True, message="示例检查"),),
        )
        self.assertEqual(ValidationResult.model_validate_json(result.model_dump_json()), result)

        # 模拟服务端错误地混合通过结论与失败明细。
        inconsistent = result.model_dump()
        inconsistent["checks"][0]["passed"] = False
        with self.assertRaises(ValidationError):
            ValidationResult.model_validate(inconsistent)

    def test_distinct_baseline_nodes(self) -> None:
        """参数化用例按完整节点名区分，重复节点不得改变分母。"""
        node = BaselineNode(node_id="tests/test_page.py::test_offset[1]", outcome="passed")
        with self.assertRaises(ValidationError):
            Baseline(
                baseline_id="baseline_example",
                index_id="index_example",
                profile="page",
                nodes=(node, node),
            )

    def test_finished_run_counts_only_baseline(self) -> None:
        """新增通过项不能掩盖基线失败，缺失节点必须显式补齐。"""
        failed = NodeComparison(
            node_id="test_first", before="passed", after="failed", duration_ms=10, reason="断言失败",
        )
        added = NodeComparison(
            node_id="test_new", before="missing", after="passed", duration_ms=6, reason="新增节点",
        )
        result = RunDetail(
            run_id="run_1", status="finished", total=1, passed=0, nodes=[failed], added_nodes=[added],
        )
        # 分别尝试虚增通过数、漏掉基线节点、将同一节点重复归类。
        for change in ({"passed": 1}, {"total": 2}, {"added_nodes": [failed]}):
            with self.assertRaises(ValidationError):
                RunDetail.model_validate({**result.model_dump(), **change})

    def test_metric_keeps_zero_denominator_explanation(self) -> None:
        """检查结果能够区分零通过率与无可用样本。"""
        self.assertEqual(Metric(numerator=0, denominator=3).value, 0)
        unavailable = Metric(numerator=0, denominator=0, reason="无可用基线")
        self.assertIsNone(unavailable.model_dump()["value"])
        with self.assertRaises(ValidationError):
            Metric(numerator=0, denominator=0)
