"""从 backend 目录运行 python -m app，启动本机开发服务。"""

import uvicorn

from app.config import Settings

if __name__ == "__main__":
    # 仅监听本机，开发时变更 Python 源文件可自动重载。
    uvicorn.run("app.main:app", host="127.0.0.1", port=Settings().port, reload=True)
