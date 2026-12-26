"""独立 pytest 插件：用完整 node_id 落盘收集与 setup/call/teardown 结果。

该文件所在目录会被加入测试子进程的模块搜索路径并显式加载，不能导入平台 app 包，
以免与被测仓库自己的 app 包重名。每次钩子都原子覆盖小型 JSON，进程超时
或中途退出时仍能保留已报告节点。
"""

from __future__ import annotations

import json
import os
from pathlib import Path

_STATE = {
    "collected": [],
    "phases": {},
    "collection_errors": [],
    "complete": False,
    "exitstatus": None,
}


def _write() -> None:
    """旁路保存探针数据，绝不修改被测源码或测试文件。"""
    target = os.environ.get("PLATFORM_RUNNER_PROBE")
    if not target:
        return
    path = Path(target)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        temporary.write_text(json.dumps(_STATE, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        os.replace(temporary, path)
    except OSError:
        # 探针写盘失败由父进程根据缺失或不完整报告判为 failed，不掩盖原始测试结果。
        pass


def pytest_collection_finish(session) -> None:
    """收集结束后冻结完整节点顺序，包含跨文件同名与参数化后缀。"""
    _STATE["collected"] = [item.nodeid for item in session.items]
    _write()


def pytest_collectreport(report) -> None:
    """单列导入失败、语法错误等收集异常，不把它们当作零项通过。"""
    if report.failed:
        _STATE["collection_errors"].append({"nodeid": report.nodeid, "when": report.when})
        _write()


def pytest_runtest_logreport(report) -> None:
    """按节点记录各阶段结果与耗时；父进程在终止后自行汇总最终状态。"""
    phases = _STATE["phases"].setdefault(report.nodeid, {})
    phases[report.when] = {
        "outcome": report.outcome,
        "duration": report.duration,
        "wasxfail": hasattr(report, "wasxfail"),
    }
    _write()


def pytest_sessionfinish(session, exitstatus) -> None:
    """只有 pytest 正常走到会话结束才标记 complete。"""
    _STATE["complete"] = True
    _STATE["exitstatus"] = int(exitstatus)
    _write()
