"""后端仅从本机环境与 backend/.env 读取配置。"""

from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# 固定配置和数据目录，避免从不同目录启动时误建多份数据库。
BACKEND_ROOT = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    """显式环境变量优先于本地文件，未提供时采用开发默认值。"""

    model_config = SettingsConfigDict(
        env_file=BACKEND_ROOT / ".env",
        env_file_encoding="utf-8",
        env_prefix="PLATFORM_",
        extra="forbid",
    )

    db_path: Path = Field(default=Path("var/platform.sqlite3"), description="平台数据库位置")
    port: int = Field(default=8000, ge=1, le=65535, description="本机 HTTP 端口")
    runner_config: Path = Field(
        default=Path("var/runner/config.json"),
        description="受信的执行器 JSON 配置；文件不存在时视为尚未登记根目录和测试配置",
    )
    runner_data_dir: Path = Field(
        default=Path("var/runner"),
        description="工作树、脱敏日志和测试结果等库外制品目录",
    )

    @field_validator("db_path", "runner_config", "runner_data_dir")
    @classmethod
    def resolve_db_path(cls, value: Path) -> Path:
        """相对路径以应用目录为起点，绝对路径可用于测试隔离。"""
        return (BACKEND_ROOT / value).resolve()
