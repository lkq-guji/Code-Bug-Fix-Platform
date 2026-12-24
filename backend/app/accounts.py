"""本机账户只保留 Argon2 哈希和授权根别名，不向前端发送口令或实际路径。"""

import argparse
import json
import os
from getpass import getpass
from pathlib import Path
from typing import Literal

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from pydantic import BaseModel, Field, SecretStr

from app.config import Settings
from app.domain.common import Contract, Identifier

Role = Literal["maintainer", "evaluator"]  # 维护者可登记和冻结，评测员只读。
hasher = PasswordHasher()  # 每次生成哈希时由库独立产生随机盐。


class Credentials(Contract):
    """登录和首次建号共用的输入结构，避免口令出现在对象的日志表示中。"""

    username: Identifier = Field(description="本机用户名，使用字母、数字、下划线或短横线")
    password: SecretStr = Field(min_length=8, max_length=256, description="本机口令，8 至 256 个字符")


class Account(BaseModel):
    """私有配置。每个账号只能查看分配给它的根目录。"""

    role: Role = Field(description="账户角色")
    roots: list[Identifier] = Field(min_length=1, description="允许访问的根目录别名")
    password_hash: str = Field(repr=False, description="口令验证串")

    def accepts(self, password: SecretStr) -> bool:
        """仅用本机哈希验证输入，失败时不给出账号是否存在的细节。"""
        try:
            return hasher.verify(self.password_hash, password.get_secret_value())
        except (VerificationError, ValueError):
            return False


def read_accounts(path: Path) -> dict[str, Account]:
    """丢失配置时不自动给出权限，已有文件损坏则停止读取。"""
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    return {name: Account.model_validate(record) for name, record in data.items()}


def add_account(settings: Settings, credentials: Credentials, role: Role, roots: list[str], *, first=False) -> None:
    """网页只允许独占创建首个账户。命令行可另增账号，绝不覆盖同名用户。"""
    path = settings.accounts_path
    if not roots or not set(roots).issubset(settings.roots):
        raise ValueError("授权根没有在当前配置中登记")
    records = read_accounts(path)
    if (first and path.exists()) or credentials.username in records:
        raise FileExistsError("账户已初始化")
    records[credentials.username] = Account(
        role=role, roots=roots, password_hash=hasher.hash(credentials.password.get_secret_value()),
    )
    data = json.dumps({k: v.model_dump() for k, v in records.items()}, ensure_ascii=False, indent=2)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # 首次创建使用排他写入，防止两个浏览器同时取得首位维护者权限。
    target = path if first else path.with_suffix(".new")
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as output:
        output.write(data)
    if not first:
        target.replace(path)


if __name__ == "__main__":
    # 本机管理员在终端输入口令，避免命令历史中残留明文。
    parser = argparse.ArgumentParser(description="添加本机账户，已有账号不受影响")
    parser.add_argument("username", help="字母、数字、短横线或下划线")
    parser.add_argument("--role", choices=("maintainer", "evaluator"), default="evaluator")
    parser.add_argument("--root", action="append", required=True, help="允许的根别名，可重复")
    options = parser.parse_args()
    config = Settings()
    if not config.accounts_path.exists() and options.role != "maintainer":
        parser.error("请先在页面创建首位维护者")
    secret = getpass("请输入本机口令（8 至 256 位）: ")
    if not 8 <= len(secret) <= 256 or secret != getpass("再次输入口令: "):
        parser.error("口令长度不符或两次输入不一致")
    try:
        add_account(config, Credentials(username=options.username, password=SecretStr(secret)),
                    options.role, options.root)
    except (ValueError, FileExistsError):
        parser.error("请检查用户名、授权根及账号是否重复")
    print("已添加本机账户")
