"""从固定版本下载多语模型并核对发布文件，日常检索过程不访问网络。"""

from hashlib import file_digest
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

from app.config import BACKEND_ROOT

VERSION = "761b726dd34fb83930e26aab4e9ac3899aa1fa78"
ORIGIN = f"https://huggingface.co/Xenova/multilingual-e5-small/resolve/{VERSION}/"
FILES = {
    "tokenizer.json": "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39",
    "onnx/model_quantized.onnx": "f80102d3f2a1229f387d3c81909990d8945513e347b0eab049f7de3c6f98c193",
}


def checksum(path: Path) -> str:
    """按流读取，避免将整个 ONNX 文件加载到内存。"""
    with path.open("rb") as source:
        return file_digest(source, "sha256").hexdigest()


def install(directory: Path) -> None:
    """先下载到临时文件，完整性校验通过后才启用。保留已有的不同版本。"""
    directory.mkdir(parents=True, exist_ok=True)
    for name, digest in FILES.items():
        path = directory / Path(name).name
        if path.exists():
            if checksum(path) != digest:
                raise ValueError(f"{path.name} 与指定版本不符，请先核对已有文件")
        else:
            target = NamedTemporaryFile(dir=directory, delete=False)
            temp = Path(target.name)
            try:
                with target, urlopen(ORIGIN + name, timeout=120) as response:
                    while data := response.read(1024 * 1024):
                        target.write(data)
                if checksum(temp) != digest:
                    raise ValueError(f"{path.name} 校验失败")
                temp.replace(path)
            finally:
                temp.unlink(missing_ok=True)
        print(f"{path.name} 已校验")


if __name__ == "__main__":
    install(BACKEND_ROOT / "var" / "e5")
