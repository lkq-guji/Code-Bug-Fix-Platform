"""生成可复现的测试提交。生产文件保持上游原样，平台不向上游写入。"""
import json
import os
import subprocess
from pathlib import Path

base = Path(__file__).resolve().parents[1] / "backend"
revision = "26a4b4537b0b4c365a9fa4a70a2f19ea0dde71fe"
root = base / "var/acceptance/repos"
repo = root / "tiles"
entry = "src/titiler/core/tests/test_rendering.py"
test = '''

def test_auto_partial_alpha():
    """A nonzero alpha can still be translucent."""
    image = ImageData(numpy.ones((1, 16, 16), dtype="uint8"))
    content, media = render_image(image, colormap={1: (100, 100, 100, 50)})
    assert media == "image/png"
    with MemoryFile(content) as mem, mem.open() as dataset:
        assert dataset.read()[:, 0, 0].tolist() == [100, 100, 100, 50]
'''


def git(*args):
    env = dict(os.environ, GIT_AUTHOR_DATE="2026-01-01T00:00:00Z", GIT_COMMITTER_DATE="2026-01-01T00:00:00Z")
    return subprocess.check_output(["git", "-c", "user.name=Course Fixture", "-c", "user.email=test@example.invalid",
                                    "-c", "core.autocrlf=false", *args], cwd=repo, env=env)


if __name__ == "__main__":
    repo.mkdir(parents=True, exist_ok=False)
    git("clone", "--no-checkout", "--no-hardlinks", str(base.parent.parent / "target-repos/titiler"), ".")
    git("checkout", "--detach", revision)
    (repo / entry).write_bytes(git("show", revision + ":" + entry) + test.encode())
    git("add", entry)
    git("commit", "--no-gpg-sign", "-m", "Exercise automatic format selection with partial alpha")
    assert git("diff", "--name-only", revision).decode().strip() == entry
    cfg = {"roots": {"course": str(root)}, "profiles": {"titiler_rendering": {
        "python": str(base / "var/tile-env/Scripts/python.exe"),
        "pytest_args": ["-q", "-o", "pythonpath=src/titiler/core", entry]}}}
    (root.parent / "config.json").write_text(json.dumps(cfg), encoding="utf8")
    print(git("rev-parse", "HEAD").decode().strip())
