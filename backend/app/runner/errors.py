"""执行器内部错误；对外只暴露稳定错误码和脱敏说明。"""

from __future__ import annotations


class RunnerError(Exception):
    """可预期的执行环境问题，不把 Git、SQLite 或本机路径原样交给接口。"""

    def __init__(self, code: str, message: str, *, detail: str | None = None) -> None:
        super().__init__(message)
        self.code = code  # 稳定错误码，供调用方和阻断原因使用
        self.message = message  # 可公开的中文提示
        self.detail = detail  # 仅供本机排查的底层摘要，不直接写入响应
