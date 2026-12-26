"""执行器的受信配置、后台线程和数据目录。

网页只提交配置别名，真实仓库根目录、解释器、pytest 参数和超时全部从本机
JSON 配置读取。配置不属于接口输入，也不由测试进程生成。
"""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from app.config import Settings


class RunnerProfile(BaseModel):
    """一种受审查的测试配置：解释器、pytest 参数及每次运行上限。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    python: Path = Field(description="目标仓库专用虚拟环境的 Python 解释器")
    pytest_args: tuple[str, ...] = Field(
        default=("-q",), description="追加给 python -m pytest 的固定参数数组",
    )
    timeout_seconds: int = Field(default=180, ge=1, le=3600, description="单次测试进程超时秒数")

    def resolved_python(self) -> Path:
        """将配置的解释器路径解析为绝对路径。"""
        return self.python.expanduser().resolve()


class RunnerConfig(BaseModel):
    """root_key 到授权根目录、profile 到测试配置的白名单映射。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    roots: dict[str, Path] = Field(default_factory=dict, description="允许访问的本机根目录")
    profiles: dict[str, RunnerProfile] = Field(default_factory=dict, description="已审查的测试配置")


@dataclass
class RunnerRuntime:
    """一次应用进程共享的执行环境；测试在独立线程和独立 SQLite 连接中运行。"""

    db_path: Path
    data_dir: Path
    config: RunnerConfig
    _executor: ThreadPoolExecutor | None = field(default=None, init=False, repr=False)
    _executor_lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)
    _cancel_events: dict[str, threading.Event] = field(default_factory=dict, init=False, repr=False)

    @property
    def artifact_root(self) -> Path:
        """补丁、JUnit、脱敏日志及报告引用的共同根目录。"""
        return self.data_dir / "artifacts"

    @property
    def worktree_root(self) -> Path:
        """只存放本执行器创建的 detached Git worktree。"""
        return self.data_dir / "worktrees"

    @classmethod
    def from_settings(cls, settings: Settings) -> "RunnerRuntime":
        """读取可选 JSON；文件缺失代表尚未登记配置，不影响健康检查和其他模块。"""
        path = settings.runner_config
        config = RunnerConfig.model_validate_json(path.read_text(encoding="utf-8")) if path.exists() else RunnerConfig()
        return cls(db_path=settings.db_path, data_dir=settings.runner_data_dir, config=config)

    def submit(self, run_id: str) -> bool:
        """把已登记的运行交给单线程队列，避免导入时形成模块循环。"""
        from app.runner.service import execute_run

        with self._executor_lock:
            if self._executor is None:
                self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="runner")
            self._cancel_events[run_id] = threading.Event()
            try:
                self._executor.submit(execute_run, run_id, self)
                return True
            except RuntimeError:
                self._cancel_events.pop(run_id, None)
                return False

    def request_cancel(self, run_id: str) -> bool:
        """通知本进程中正在排队或执行的运行终止子进程树，返回是否找到活动登记。"""
        with self._executor_lock:
            event = self._cancel_events.get(run_id)
        if event is None:
            return False
        event.set()
        return True

    def cancel_event(self, run_id: str) -> threading.Event | None:
        """仅供执行线程读取取消信号，不向接口暴露内部对象。"""
        with self._executor_lock:
            return self._cancel_events.get(run_id)

    def release_cancel(self, run_id: str) -> None:
        """执行线程写入终态并清理后移除活动登记，使取消请求不会误作用到后续运行。"""
        with self._executor_lock:
            self._cancel_events.pop(run_id, None)

    def shutdown(self, *, wait: bool = True) -> None:
        """停止接收新任务；正常退出等待当前任务完成，强制终止由重启恢复处理。"""
        with self._executor_lock:
            executor, self._executor = self._executor, None
        if executor is not None:
            executor.shutdown(wait=wait, cancel_futures=False)
