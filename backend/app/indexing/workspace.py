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
from app.indexing import scope, snapshot, bootstrap
from app.indexing.overview import failure_hints
from app.indexing.python_tree import structure
from app.runner.contracts import Snapshot
from app.runner.diagnostics import explain
from app.storage.requests import WriteKey

# 两人使用同一份演示提交。快捷入口仍要经过普通登记和范围校验。
TITILER_REVISION = "26a4b4537b0b4c365a9fa4a70a2f19ea0dde71fe"
TITILER_ALPHA = "507a96cec8ae16be42a1dacdc77400736ca54299"
TITILER_MODULE = "src/titiler/core/titiler/core"
BLOCKER = "正式索引仍需测试基线。可先检索模块和预览定位证据，暂不能创建修复任务"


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
        self.runtime = None
        self.runner_profiles = {}
        self.runner_roots = {}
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
                if "titiler_rendering" in self.runner_profiles and (root / "titiler-alpha" / ".git").is_dir():
                    sample = Sample(root_key=name, relative_path="titiler-alpha", ref=TITILER_ALPHA,
                                    module=TITILER_MODULE, profile="titiler_rendering")
                    break
                if (root / "titiler" / ".git").is_dir():
                    sample = Sample(root_key=name, relative_path="titiler", ref=TITILER_REVISION,
                                    module=TITILER_MODULE, profile="titiler_rendering")
                    break
        local_repos = {}
        plain_folders = {}
        if self.settings.local_workspace:
            for key, root in self.roots.items():
                names = []
                plain_folders[key] = []
                try:
                    for folder in root.iterdir():
                        if folder.name.startswith("."):
                            continue
                        try:
                            candidate = snapshot.local_folder(root, folder.name)
                            if bootstrap.has_git(candidate):
                                snapshot.local_repository(root, folder.name)
                            elif bootstrap.available(root, candidate):
                                plain_folders[key].append(folder.name)
                            else:
                                continue
                        except ApiError:
                            continue
                        names.append(folder.name)
                except OSError:
                    continue
                local_repos[key] = sorted(names)
        return Workspace(profiles=profiles, repositories=repositories, scopes=scopes,
                         sample=sample, local_repos=local_repos, plain_folders=plain_folders)

    def repository(self, repo_id: str) -> SnapshotRef:
        """对象不存在和不属于当前授权根统一返回 404。"""
        row = self.db.execute("SELECT * FROM repositories WHERE repo_id=?", (repo_id,)).fetchone()
        if not row or row["root_key"] not in self.roots:
            raise ApiError(404, "REPOSITORY_UNKNOWN", "仓库快照不存在或不可访问")
        return snapshot_ref(row)

    def location(self, repo: SnapshotRef) -> Path:
        """重新检查实际目录，防止登记后原文件夹被替换为外部链接。"""
        return snapshot.local_repository(self.roots[repo.root_key], repo.relative_path)

    def test_options(self, repo: SnapshotRef, tree: list[snapshot.Entry]):
        """只检查固定提交和本机登记的命令，检测过程不导入或执行目标代码。"""
        paths = {item.path for item in tree if item.mode in {"100644", "100755"}
                 and scope.classification(item)[0] != "excluded"}
        tests = sorted(path for path in paths if scope.test_file(path))
        entries = {}
        problems = {}
        root = self.runner_roots.get(repo.root_key)
        for key, profile in self.settings.profiles.items():
            if key in {"auto_checks", "auto_tests"}:
                continue
            path = profile.entry.split("::")[0]
            if path not in paths and not any(test.startswith(path + "/") for test in tests):
                continue
            entries[key] = profile.entry
            runner = self.runner_profiles.get(key)
            if not root or root.resolve() != self.roots[repo.root_key]:
                problems[key] = "测试服务尚未接入当前仓库目录。请核对本机执行配置中的授权根目录。"
            elif not runner or profile.entry not in runner.pytest_args:
                problems[key] = f"已找到 {path}，但本机没有对应的测试配置。请改选可用入口，或在执行配置中为 {key} 登记该路径。"
            elif not runner.resolved_python().is_file():
                problems[key] = "测试环境的 Python 解释器不存在，请检查本机执行配置中的解释器路径。"
        return tests, entries, problems

    def test_problem(self, repo: SnapshotRef, key: str) -> str | None:
        tree = snapshot.list_tree(self.location(repo), repo.revision)
        tests, entries, problems = self.test_options(repo, tree)
        if key in {"auto_checks", "auto_tests"}:
            if key == "auto_checks" and tests:
                return "此版本已有项目测试，请使用原有测试。"
            if key == "auto_tests" and not tests:
                return "当前版本没有可自动发现的测试。"
            runner = self.runner_profiles.get(key)
            if not runner or not runner.resolved_python().is_file():
                return "本机自动检查环境不可用。"
            return None
        if key in entries:
            return problems.get(key)
        if not tests:
            return "这个提交中未找到 pytest 测试文件。请选择含测试的版本，或提交测试文件后重新接入仓库。"
        return "当前测试入口与仓库不匹配。请重新选择测试配置，或为检测出的测试目录登记执行环境。"

    def describe(self, repo_id: str) -> RepositoryView:
        """从绑定的提交统计可选模块、测试分布和文件数。"""
        repo = self.repository(repo_id)
        folder = self.location(repo)
        tree = snapshot.list_tree(folder, repo.revision)
        tests, entries, problems = self.test_options(repo, tree)
        profiles = self.settings.profiles
        default = "pytest" if "pytest" in profiles else next(iter(profiles))
        suggested = next((key for key in entries if key not in problems), next(iter(entries), default))
        if not tests and "auto_checks" in self.runner_profiles and "auto_checks" in profiles:
            suggested = "auto_checks"
        return RepositoryView(
            **repo.model_dump(), branch=snapshot.branch(folder), file_count=len(tree), test_count=len(tests),
            test_dirs=sorted({str(PurePosixPath(path).parent) for path in tests}),
            test_entries=entries, test_problems=problems,
            suggested_profile=suggested, modules=scope.modules(tree),
        )

    def register(self, body: RegisterRepository, key: WriteKey) -> RepositoryView:
        """API-01 先解析分支再登记；相同路径和完整提交只生成一个快照。"""
        if body.root_key not in self.roots:
            raise ApiError(403, "ROOT_DENIED", "没有该目录的登记权限")
        previous = key.lookup(self.db)
        if previous:
            return self.describe(previous)
        root = self.roots[body.root_key]
        folder = snapshot.local_folder(root, body.relative_path)
        initialized = False
        if not bootstrap.has_git(folder):
            initialized = bootstrap.initialize(root, body.relative_path, body.ref)
        folder = snapshot.local_repository(root, body.relative_path)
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

        return self.describe(key.record(self.db, save)).model_copy(update={"initialized": initialized})

    def config_hash(self, profile: str) -> str:
        """测试入口或规则变化时禁止复用旧的授权范围，防止只读范围被静默扩大。"""
        if profile not in self.settings.profiles:
            raise ApiError(422, "PROFILE_UNKNOWN", "请选择已登记的测试配置", field="profile")
        settings = {
            "profile": self.settings.profiles[profile].model_dump(),
            "parser": "tree-sitter-python/0.25", "scope_rules": 1, "vector_model": None,
        }
        if profile in self.runner_profiles:
            settings["runner"] = self.runner_profiles[profile].model_dump(mode="json")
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
        row, repo = self.registered(index_id)
        baseline = self.db.execute(
            "SELECT run_id FROM runs WHERE index_id=? AND attempt_id IS NULL AND status='finished' ORDER BY rowid DESC LIMIT 1",
            (index_id,),
        ).fetchone()
        nodes = []
        if baseline and row["status"] == "ready":
            nodes = [dict(r) for r in self.db.execute(
                "SELECT node_id,outcome,duration_ms,reason FROM test_nodes WHERE run_id=? ORDER BY node_id", (baseline[0],))]
        failed = row["status"] == "failed"
        problem = self.test_problem(repo, row["profile"]) if row["status"] in {"queued", "failed"} else None
        auto = None
        if problem and row["profile"] not in {"auto_tests", "auto_checks"}:
            root = self.runner_roots.get(repo.root_key)
            if root and root.resolve() == self.roots[repo.root_key] and "auto_checks" in self.runner_profiles:
                auto = "auto_tests" if self.describe(repo.repo_id).test_count else "auto_checks"
        errors = []
        newer = None
        if failed:
            last = self.db.execute(
                "SELECT run_id,status,exit_code FROM runs WHERE index_id=? AND attempt_id IS NULL ORDER BY rowid DESC LIMIT 1",
                (index_id,)).fetchone()
            if self.runtime and last and last["status"] != "finished":
                errors.append(explain(self.runtime, last["run_id"], last["status"], last["exit_code"]))
            else:
                errors.append("上次检查未完成，请核对模块内是否有可解析的 Python 函数和可用的测试入口。")
            try:
                head = snapshot.resolve_ref(self.location(repo), "HEAD")
                if head != repo.revision:
                    newer = head
            except ApiError:
                pass
        hints = {}
        if any(node["outcome"] in {"failed", "error"} for node in nodes):
            names = {r[0].split(".")[-1] for r in self.db.execute(
                "SELECT qualified_name FROM symbols WHERE index_id=?", (index_id,))}
            hints = failure_hints(self.verified_scope(index_id)[1], nodes, names)
        return IndexProgress(
            failure_hints=hints,
            **scope_ref(row).model_dump(), file_count=len(json.loads(row["allowed_paths"])),
            baseline_id=baseline[0] if baseline and row["status"] == "ready" else None,
            nodes=nodes, errors=errors, current_head=newer,
            test_problem=problem, auto_profile=auto,
            blocker=BLOCKER if row["status"] == "queued" else None,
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
