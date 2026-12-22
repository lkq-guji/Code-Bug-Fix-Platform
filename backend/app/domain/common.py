"""前后端及验证模块共用的标识、响应信封和错误格式。"""

from typing import Annotated, Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field

# 网页只能传服务端分配的标识，禁止混入文件路径。
Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
Revision = Annotated[str, Field(pattern=r"^(?:[a-f0-9]{40}|[a-f0-9]{64})$")]
Payload = TypeVar("Payload")  # 每个路由通过泛型指定 data 的类型。


class Contract(BaseModel):
    """拒绝未知字段和隐式类型转换，防止联调时静默丢失数据。"""

    model_config = ConfigDict(extra="forbid", strict=True)


class Success(Contract, Generic[Payload]):
    """成功响应保留请求编号，便于对照服务端日志。"""

    request_id: str = Field(description="同一编号也通过 X-Request-Id 返回。")
    data: Payload = Field(description="对应接口的业务内容")


class ErrorDetail(Contract):
    """前端按稳定的错误码分流，提示文字仅供展示。"""

    code: str = Field(description="机器可读的错误码")
    message: str = Field(description="脱敏后的中文提示")
    retryable: bool = Field(default=False, description="是否适合稍后重试")
    field: str | None = Field(default=None, description="可选的校验失败字段")


class Failure(Contract):
    """业务、参数校验和框架异常共用此结构。"""

    request_id: str = Field(description="用于追踪本次失败")
    error: ErrorDetail = Field(description="错误详情")
