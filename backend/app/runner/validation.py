"""补丁校验入口，由修复服务内部调用。"""

from collections.abc import Sequence

from .contracts import Snapshot, TargetSymbol, ValidationResult


def validate_patch(
    snapshot: Snapshot,
    allowed_paths: Sequence[str],
    target_symbol: TargetSymbol,
    diff: str,
) -> ValidationResult:
    """按固定快照、授权路径和目标函数校验统一差异，返回与内容绑定的结论。"""
    # 对接前禁止给出通过结论。后续仅在独立工作树试应用差异。
    raise NotImplementedError("补丁校验器待接入")
