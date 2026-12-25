"""保存一份可复查的练习样本实测记录，输出可直接转发的交接摘要。

从 backend 目录执行：
    .\\.venv\\Scripts\\python.exe tests\\runner\\run_demo.py --output var\\practice-evidence

每次在 output 下新建唯一子目录，不覆盖、不删除既有记录。临时仓库、SQLite、
工作树、日志和 JUnit 均留在该目录内，且整个 backend/var 已被 Git 忽略。
"""

from __future__ import annotations

import argparse
import difflib
import json
import platform
import sys
import time
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.runner.repository import persist_validation, utc_now  # noqa: E402
from app.runner import reports  # noqa: E402
from app.runner.service import get_run, start_run  # noqa: E402
from app.runner.validation import validate_patch  # noqa: E402
from app.domain.evaluation import CreateSuite, SuiteCase  # noqa: E402
from tests.runner.support import (  # noqa: E402
    CORRECT_DIFF,
    PAGE_PATH,
    PAGE_TESTS,
    WRONG_FIX_DIFF,
    make_practice,
)


def wait_run(workspace, receipt):
    """等待后台终态，返回 API-08 使用的同一 RunDetail 结构。"""
    deadline = time.monotonic() + 30
    with workspace.connect() as db:
        while time.monotonic() < deadline:
            detail = get_run(receipt.run_id, db=db, runtime=workspace.runtime)
            if detail.status not in {"queued", "running"}:
                return detail
            time.sleep(0.05)
    raise RuntimeError(f"练习运行 {receipt.run_id} 未在 30 秒内结束")


def main() -> int:
    parser = argparse.ArgumentParser(description="生成并实测人工核对的练习样本")
    parser.add_argument("--output", default="var/practice-evidence", help="记录父目录，相对 backend")
    options = parser.parse_args()
    parent = (BACKEND_ROOT / options.output).resolve()
    stamp = time.strftime("%Y%m%d-%H%M%S")
    run_root = parent / f"practice-{stamp}-{time.time_ns() % 100000:05d}"
    workspace = make_practice(run_root, prepare=True)
    before_status = workspace.status()
    summary: dict[str, object] = {
        "label": "练习样本（动态生成的临时 Git 仓库，不是真实仓库评测）",
        "measured_at_utc": utc_now(),
        "python_version": platform.python_version(),
        "repository_revision": workspace.revision,
        "evidence_root": str(run_root),
    }
    report_markdown = ""
    report_json = ""
    try:
        with workspace.connect() as db:
            baseline = db.execute(
                "SELECT run_id,status,exit_code,elapsed_ms FROM runs WHERE attempt_id IS NULL"
            ).fetchone()
            baseline_nodes = [dict(row) for row in db.execute(
                "SELECT node_id,outcome,duration_ms,reason FROM test_nodes WHERE run_id=? ORDER BY rowid",
                (baseline["run_id"],),
            )]
            validation = validate_patch(
                workspace.snapshot, [PAGE_PATH], workspace.target, CORRECT_DIFF,
                runtime=workspace.runtime, db=db,
            )
            if not validation.passed or validation.patch_id is None:
                raise RuntimeError("人工核对的正确补丁未通过静态校验")
            patch_id = persist_validation(db, workspace.runtime, "attempt_practice", validation, CORRECT_DIFF)
            receipt = start_run(
                "attempt_practice", patch_id, "page", f"practice-correct-{int(time.time())}",
                db=db, runtime=workspace.runtime,
            )
        correct = wait_run(workspace, receipt)
        summary["baseline"] = {
            "run_id": baseline["run_id"], "status": baseline["status"], "exit_code": baseline["exit_code"],
            "nodes": baseline_nodes,
        }
        summary["correct_patch"] = {
            "patch_id": patch_id,
            "static_checks": [item.name for item in validation.checks if item.passed],
            "run_id": correct.run_id,
            "detail": correct.model_dump(mode="json"),
        }

        # 再登记一个独立轮次验证“修复后仍失败”，不覆盖正确补丁的历史记录。
        with workspace.connect() as db, db:
            db.execute(
                """
                INSERT INTO attempts(attempt_id,task_id,seq,symbol_id,status,candidate_id)
                VALUES ('attempt_wrong','task_practice',2,?,'generating','candidate_practice')
                """,
                (workspace.target.symbol_id,),
            )
        with workspace.connect() as db:
            wrong_validation = validate_patch(
                workspace.snapshot, [PAGE_PATH], workspace.target, WRONG_FIX_DIFF,
                runtime=workspace.runtime, db=db,
            )
            if not wrong_validation.passed or wrong_validation.patch_id is None:
                raise RuntimeError("练习用错误修复应是语法合法且范围合法的可执行补丁")
            wrong_patch_id = persist_validation(
                db, workspace.runtime, "attempt_wrong", wrong_validation, WRONG_FIX_DIFF,
            )
            wrong_receipt = start_run(
                "attempt_wrong", wrong_patch_id, "page", f"practice-wrong-{int(time.time())}",
                db=db, runtime=workspace.runtime,
            )
        wrong = wait_run(workspace, wrong_receipt)
        summary["still_failing_patch"] = {
            "patch_id": wrong_patch_id,
            "run_id": wrong.run_id,
            "detail": wrong.model_dump(mode="json"),
        }

        # 同时改生产文件与测试断言的整份差异必须在执行前拒绝。
        changed_tests = PAGE_TESTS.replace("offset(2, 10) == 10", "offset(2, 10) == 0")
        test_diff = "".join(difflib.unified_diff(
            PAGE_TESTS.splitlines(keepends=True), changed_tests.splitlines(keepends=True),
            fromfile="a/tests/test_page.py", tofile="b/tests/test_page.py",
        ))
        with workspace.connect() as db:
            rejected = validate_patch(
                workspace.snapshot, [PAGE_PATH], workspace.target, CORRECT_DIFF + test_diff,
                runtime=workspace.runtime, db=db,
            )
        summary["rejected_test_modification"] = {
            "passed": rejected.passed,
            "sha256": rejected.sha256,
            "failed_checks": [item.model_dump(mode="json") for item in rejected.checks if not item.passed],
        }
        summary["original_workspace_unchanged"] = workspace.status() == before_status
        summary["original_source_unchanged"] = workspace.original_page() == (
            "def offset(page, size):\n    return 0\n"
        )
        summary["remaining_worktrees"] = [
            path.name for path in workspace.runtime.worktree_root.iterdir()
        ] if workspace.runtime.worktree_root.exists() else []

        # API-15 登记冻结清单；API-10 按最终轮复算，并同时导出结构完全相同的数据。
        with workspace.connect() as db:
            receipt = reports.create_suite(
                db,
                CreateSuite(
                    name="分页练习套件（练习样本）",
                    repo_id=workspace.snapshot.repo_id,
                    cases=[SuiteCase(
                        case_id="practice-page", task_id="task_practice",
                        truth_ref="practice_reference_only", source_type="seeded",
                    )],
                ),
                f"practice-suite-{time.time_ns()}",
            )
            report = reports.build_report(db, receipt.suite_id)
            report_markdown = reports.render_markdown(report)
            report_json = json.dumps(report.model_dump(mode="json"), ensure_ascii=False, indent=2)
        summary["evaluation_report"] = {
            "suite_id": receipt.suite_id,
            "manifest_hash": receipt.manifest_hash,
            "case_count": receipt.case_count,
            "report": report.model_dump(mode="json"),
            "files": {"json": "report.json", "markdown": "report.md"},
        }
    finally:
        workspace.runtime.shutdown()
    run_root.mkdir(parents=True, exist_ok=True)
    (run_root / "report.md").write_text(report_markdown, encoding="utf-8")
    (run_root / "report.json").write_text(report_json + "\n", encoding="utf-8")
    output = run_root / "summary.json"
    output.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
