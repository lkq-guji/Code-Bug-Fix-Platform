"""基线采集入口和 pytest 执行器预留位置。"""

from .contracts import Baseline, Snapshot


def prepare_baseline(snapshot: Snapshot, profile: str) -> Baseline:
    """按快照与服务端测试配置别名采集基线，返回完整节点及结果。"""
    # 由后端配置解析解释器和测试参数，接口层不接收任意命令。
    raise NotImplementedError("基线采集器待接入")
