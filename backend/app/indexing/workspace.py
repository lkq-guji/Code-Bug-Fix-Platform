"""登记仓库、冻结单模块范围、恢复工作区和预览已提交的源码。"""

import json
import sqlite3
from hashlib import sha256
from pathlib import Path, PurePosixPath
from uuid import uuid4

from app.api.common import ApiError
from app.config import Settings
from app.domain.core import CreateIndex, IndexReceipt, RegisterRepository
from app.domain.workspace import (
    FilePreview, IndexProgress, Preview, RepositoryView, Sample, ScopeHandoff, ScopeRef, SnapshotRef, Workspace,
)
from app.indexing import scope, snapshot
from app.indexing.python_tree import structure
from app.runner.contracts import Snapshot
from app.storage.requests import WriteKey

# 两人使用同一份演示提交。快捷入口仍要经过普通登记和范围校验。
TITILER_REVISION = "26a4b4537b0b4c365a9fa4a70a2f19ea0dde71fe"
TITILER_MODULE = "src/titiler/core/titiler/core"
BLOCKER = "等待接入测试基线和完整索引，当前可查看单文件结构"


def snapshot_ref(row: sqlite3.Row) -> SnapshotRef:
    """SQLite 布尔列使用 0/1，输出前恢复为严格布尔类型。"""
    return SnapshotRef(
        repo_id=row["repo_id"], root_key=row["root_key"], relative_path=row["relative_path"],
        revision=row["revision"], dirty=bool(row["dirty"]),
    )


def scope_ref(row: sqlite3.Row) -> ScopeRef:
    """从登记表筛出适合传给浏览器的字段。"""
    return ScopeRef(
        repo_id=row["repo_id"], index_id=row["index_id"], scope_id=row["scope_id"],
        module=row["module"], profile=row["profile"], status=row["status"],
    )


class WorkspaceService:
    """请求级服务。每次操作均以当前账号的授权根为准，不信任浏览器保存的标识。"""

    def __init__(self, db: sqlite3.Connection, settings: Settings, roots: list[str]):
        """只开放账户授权名单与当前配置同时出现的根别名。"""
        self.db = db  # 当前请求独立连接
        self.settings = settings  # 服务端测试配置
        self.roots = {k: settings.roots[k] for k in roots if k in settings.roots}

    def home(self) -> Workspace:
        """返回允许访问的快照和历史模块，避免泄露其他用户的仓库信息。"""
        repositories = [
            snapshot_ref(row) for row in self.db.execute("SELECT * FROM repositories ORDER BY rowid DESC")
            if row["root_key"] in self.roots
        ]
        visible = {item.repo_id for item in repositories}
        scopes = [
            scope_ref(row) for row in self.db.execute("SELECT * FROM indexes_registry ORDER BY rowid DESC")
            if row["repo_id"] in visible
        ]
        profiles = {name: profile.label for name, profile in self.settings.profiles.items()}
        sample = None
        if "titiler_rendering" in profiles:
            for name, root in self.roots.items():
                if (root / "titiler" / ".git").is_dir():
                    sample = Sample(root_key=name, relative_path="titiler", ref=TITILER_REVISION,
                                    module=TITILER_MODULE, profile="titiler_rendering")
                    break
        return Workspace(profiles=profiles, repositories=repositories, scopes=scopes, sample=sample)

    def repository(self, repo_id: str) -> SnapshotRef:
        """对象不存在和不属于当前授权根统一返回 404。"""
        row = self.db.execute("SELECT * FROM repositories WHERE repo_id=?", (repo_id,)).fetchone()
        if not row or row["root_key"] not in self.roots:
            raise ApiError(404, "REPOSITORY_UNKNOWN", "仓库快照不存在或不可访问")
        return snapshot_ref(row)

    def location(self, repo: SnapshotRef) -> Path:
        """重新检查实际目录，防止登记后原文件夹被替换为外部链接。"""
        return snapshot.local_repository(self.roots[repo.root_key], repo.relative_path)

    def describe(self, repo_id: str) -> RepositoryView:
        """从绑定的提交统计可选模块、测试分布和文件数。"""
        repo = self.repository(repo_id)
        folder = self.location(repo)
        tree = snapshot.list_tree(folder, repo.revision)
        paths = {entry.path for entry in tree}
        tests = [entry.path for entry in tree if scope.test_file(entry.path)]
        profiles = self.settings.profiles
        # 先匹配快照内已有的测试文件，未匹配时只建议通用配置，不宣称基线可运行。
        default = "pytest" if "pytest" in profiles else next(iter(profiles))
        suggested = next((key for key, profile in profiles.items()
                          if profile.entry.split("::")[0] in paths), default)
        return RepositoryView(
            **repo.model_dump(), branch=snapshot.branch(folder), file_count=len(tree), test_count=len(tests),
            test_dirs=sorted({str(PurePosixPath(path).parent) for path in tests}),
            suggested_profile=suggested, modules=scope.modules(tree),
        )

    def register(self, body: RegisterRepository, key: WriteKey) -> RepositoryView:
        """API-01 先解析分支再登记；相同路径和完整提交只生成一个快照。"""
        if body.root_key not in self.roots:
            raise ApiError(403, "ROOT_DENIED", "没有该目录的登记权限")
        previous = key.lookup(self.db)
        if previous:
            return self.describe(previous)
        folder = snapshot.local_repository(self.roots[body.root_key], body.relative_path)
        revision = snapshot.resolve_ref(folder, body.ref)
        changed = snapshot.dirty(folder)
        # 未提交内容只作为状态提示。先检查提交树可读，避免留下无法访问的快照。
        snapshot.list_tree(folder, revision)
        identity = (body.root_key, body.relative_path, revision)

        def save() -> str:
            """用唯一约束抵御不同请求键同时登记相同提交。"""
            self.db.execute(
                "INSERT INTO repositories(repo_id,root_key,relative_path,revision,dirty) "
                "VALUES (?,?,?,?,?) ON CONFLICT(root_key,relative_path,revision) DO UPDATE SET dirty=excluded.dirty",
                (uuid4().hex, *identity, int(changed)),
            )
            return self.db.execute(
                "SELECT repo_id FROM repositories WHERE root_key=? AND relative_path=? AND revision=?", identity,
            ).fetchone()[0]

        return self.describe(key.record(self.db, save))

    def config_hash(self, profile: str) -> str:
        """测试入口或规则变化时禁止复用旧的授权范围，防止只读范围被静默扩大。"""
        if profile not in self.settings.profiles:
            raise ApiError(422, "PROFILE_UNKNOWN", "请选择已登记的测试配置", field="profile")
        settings = {
            "profile": self.settings.profiles[profile].model_dump(),
            "parser": "tree-sitter-python/0.25", "scope_rules": 1, "vector_model": None,
        }
        return sha256(json.dumps(settings, sort_keys=True).encode()).hexdigest()

    def registered(self, index_id: str) -> tuple[sqlite3.Row, SnapshotRef]:
        """校验登记与所属快照，所有下游接口复用同一可见性判断。"""
        row = self.db.execute(
            "SELECT i.* FROM indexes_registry i JOIN repositories r ON r.repo_id=i.repo_id "
            "WHERE i.index_id=?", (index_id,),
        ).fetchone()
        if not row:
            raise ApiError(404, "INDEX_UNKNOWN", "模块记录不存在或不可访问")
        repo = self.repository(row["repo_id"])
        if row["profile"] not in self.settings.profiles or row["config_hash"] != self.config_hash(row["profile"]):
            raise ApiError(409, "SCOPE_CHANGED", "测试配置或范围规则已更新，请重新选择模块")
        return row, repo

    def freeze(self, repo_id: str, body: CreateIndex, key: WriteKey) -> IndexReceipt:
        """API-02 冻结范围，仅排队等待后续基线。单文件预览不会将完整索引改成 ready。"""
        repo = self.repository(repo_id)
        previous = key.lookup(self.db)
        if previous:
            return self.receipt(previous)
        digest = self.config_hash(body.profile)
        folder = self.location(repo)
        tree = snapshot.list_tree(folder, repo.revision)
        index_id = uuid4().hex
        files = scope.documents(folder, tree, body.module, self.settings.profiles[body.profile], index_id)
        allowed = [document.info.path for document in files if document.info.access == "source"]
        if not allowed:
            raise ApiError(422, "EMPTY_SCOPE", "该模块没有可授权的 Python 生产源码", field="module")
        identity = (repo_id, body.module, body.profile, digest)

        def save() -> str:
            """冻结写权限时排除测试、配置和二进制文件。幂等重试不丢失原有基线。"""
            self.db.execute(
                "INSERT INTO indexes_registry(index_id,scope_id,repo_id,module,profile,config_hash,status,allowed_paths) "
                "VALUES (?,?,?,?,?,?,'queued',?) ON CONFLICT(repo_id,module,profile,config_hash) DO NOTHING",
                (index_id, uuid4().hex, *identity, json.dumps(allowed, ensure_ascii=False)),
            )
            return self.db.execute(
                "SELECT index_id FROM indexes_registry WHERE repo_id=? AND module=? AND profile=? AND config_hash=?",
                identity,
            ).fetchone()[0]

        return self.receipt(key.record(self.db, save))

    def receipt(self, index_id: str) -> IndexReceipt:
        """复用原始受理编号，独立返回当前真实状态。"""
        row, _ = self.registered(index_id)
        return IndexReceipt(index_id=index_id, scope_id=row["scope_id"], status=row["status"])

    def progress(self, index_id: str) -> IndexProgress:
        """API-11 只展示登记进度，未完成正式索引时没有可交给任务的基线。"""
        row, _ = self.registered(index_id)
        return IndexProgress(
            **scope_ref(row).model_dump(), file_count=len(json.loads(row["allowed_paths"])),
            baseline_id=None, errors=[], blocker=BLOCKER if row["status"] == "queued" else None,
        )

    def verified_scope(self, index_id: str) -> tuple[SnapshotRef, list[scope.Document], int]:
        """预览与导出都重新检查提交及文件边界，不接受网页提交的自定义路径清单。"""
        row, repo = self.registered(index_id)
        folder = self.location(repo)
        tree = snapshot.list_tree(folder, repo.revision)
        files = scope.documents(folder, tree, row["module"], self.settings.profiles[row["profile"]], index_id)
        allowed = [doc.info.path for doc in files if doc.info.access == "source"]
        if allowed != json.loads(row["allowed_paths"]):
            raise ApiError(409, "SCOPE_CHANGED", "许可清单与冻结记录不一致，请重新登记范围")
        return repo, files, len(tree) - len(files)

    def handoff(self, index_id: str) -> ScopeHandoff:
        """只导出执行器所需的版本、范围和配置。源码、参考测试与本机根路径不随清单传递。"""
        repo, files, _ = self.verified_scope(index_id)
        info = self.progress(index_id)
        return ScopeHandoff(
            snapshot=Snapshot(
                repo_id=repo.repo_id, revision=repo.revision, index_id=index_id, scope_id=info.scope_id,
            ),
            module=info.module, profile=info.profile,
            allowed_paths=[doc.info.path for doc in files if doc.info.access == "source"],
        )

    def preview(self, index_id: str) -> Preview:
        """统计源文件解析结果。单文件预览不会写入正式符号表。"""
        repo, files, outside = self.verified_scope(index_id)
        # 只统计许可源码。只读测试和配置不能计入生产模块的解析成功率。
        failed = 0
        for doc in files:
            if doc.info.access == "source":
                _, doc.info.error = structure(doc.text)
                if doc.info.error:
                    failed += 1
        info = self.progress(index_id)
        return Preview(
            scope=info, snapshot=repo, files=[doc.info for doc in files],
            parsed=info.file_count - failed, failed=failed, outside=outside,
        )

    def read_file(self, index_id: str, file_id: str) -> FilePreview:
        """单次只读取指定的 Git 对象，禁止以文件名绕过冻结清单。"""
        row, repo = self.registered(index_id)
        folder = self.location(repo)
        tree = snapshot.list_tree(folder, repo.revision)
        doc = scope.documents(
            folder, tree, row["module"], self.settings.profiles[row["profile"]], index_id, only=file_id,
        )[0]
        if doc.info.access == "excluded" or (
            doc.info.access == "source" and doc.info.path not in json.loads(row["allowed_paths"])
        ):
            raise ApiError(404, "FILE_UNKNOWN", "该文件不存在或不在授权范围内")
        symbols = []
        if doc.info.path.lower().endswith(".py"):
            symbols, doc.info.error = structure(doc.text)
        return FilePreview(file=doc.info, content=doc.text, encoding=doc.encoding, symbols=symbols)
