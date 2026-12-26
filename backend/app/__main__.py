"""从 backend 目录运行 python -m app，启动本机开发服务。"""

import os

import uvicorn

from app.config import Settings

if __name__ == "__main__":
    # 临时工作树也含 Python 文件，监视整个后端会在校验时触发重启。
    os.environ.setdefault("PLATFORM_LOCAL_WORKSPACE", "true")
    uvicorn.run("app.main:app", host="127.0.0.1", port=Settings().port)
