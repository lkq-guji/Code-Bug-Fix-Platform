"""验证组的运行调度接口。实现时由 API-07、08 注入请求级数据库连接。"""

from app.domain.evaluation import RunDetail, RunReceipt


def start_run(attempt_id: str, patch_id: str, profile: str, idempotency_key: str) -> RunReceipt:
    """核验轮次、补丁摘要和配置，在短事务中登记请求键与运行并交给后台。"""
    # 接入前禁止生成运行编号或直接在原仓库执行命令。
    raise NotImplementedError("隔离运行调度待接入")


def get_run(run_id: str) -> RunDetail:
    """按运行编号对齐基线和实际节点，返回失败原因与阻断项。"""
    raise NotImplementedError("测试对照查询待接入")
