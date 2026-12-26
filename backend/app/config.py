"""后端仅从本机环境与 backend/.env 读取配置。"""

from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.domain.common import Identifier

# 固定配置和数据目录，避免从不同目录启动时误建多份数据库。
BACKEND_ROOT = Path(__file__).resolve().parents[1]


class TestProfile(BaseModel):
    """测试配置只登记相对目录和预期入口，不从网页接收命令。"""

    model_config = ConfigDict(extra="forbid")
    label: str = Field(min_length=1, description="页面可读的配置名")
    tests: str = Field(description="该仓库内只读测试目录")
    entry: str = Field(description="供执行器复核的 pytest 文件或节点")

    @field_validator("tests", "entry")
    @classmethod
    def require_relative(cls, value: str) -> str:
        """配置采用 Git 相对路径；节点名可带 pytest 的双冒号。"""
        path = value.split("::")[0]
        if "\\" in path or ":" in path or any(s in ("", ".", "..") for s in path.split("/")):
            raise ValueError("请填写仓库相对路径")
        return value


def default_profiles() -> dict[str, TestProfile]:
    """分别保存真实项目、分页练习和普通 Python 项目的测试范围。"""
    return {
        "titiler_rendering": TestProfile(
            label="TiTiler 图像渲染", tests="src/titiler/core/tests",
            entry="src/titiler/core/tests/test_rendering.py",
        ),
        "page": TestProfile(label="分页练习", tests="tests", entry="tests/test_page.py"),
        "pytest": TestProfile(label="项目测试目录", tests="tests", entry="tests"),
    }


class Settings(BaseSettings):
    """显式环境变量优先于本地文件，未提供时采用开发默认值。"""

    model_config = SettingsConfigDict(
        env_file=BACKEND_ROOT / ".env",
        env_file_encoding="utf-8",
        env_prefix="PLATFORM_",
        extra="forbid",
    )

    db_path: Path = Field(default=Path("var/platform.sqlite3"), description="平台数据库位置")
    local_workspace: bool = False
    port: int = Field(default=8000, ge=1, le=65535, description="本机 HTTP 端口")
    accounts_path: Path = Field(
        default=Path.home() / ".code-bug-fix-platform" / "accounts.json",
        description="用户目录下的本机账户配置，只保存口令哈希",
    )
    roots: dict[Identifier, Path] = Field(
        default_factory=lambda: {"course": Path("../../target-repos")}, min_length=1,
        description="允许访问的仓库父目录，对外只公开别名",
    )
    profiles: dict[Identifier, TestProfile] = Field(
        default_factory=default_profiles, min_length=1, description="服务端测试配置清单",
    )

    model_url: str = ""
    model_key: str = Field(default="", repr=False)
    model_name: str = ""
    publish_targets: dict[Identifier, str] = {}
    github_token: str = Field(default="", repr=False)
    runner_config: Path = Path("var/runner/config.json")
    runner_data_dir: Path = Path("var/runner")

    @field_validator("db_path", "runner_config", "runner_data_dir", "accounts_path")
    @classmethod
    def resolve_db_path(cls, value: Path) -> Path:
        """相对路径以应用目录为起点，绝对路径可用于测试隔离。"""
        return (BACKEND_ROOT / value).resolve()

    @field_validator("roots")
    @classmethod
    def resolve_roots(cls, roots: dict[str, Path]) -> dict[str, Path]:
        """未创建的根目录保留配置，首次登记时提示检查本机目录。"""
        return {key: (BACKEND_ROOT / value).resolve() for key, value in roots.items()}
