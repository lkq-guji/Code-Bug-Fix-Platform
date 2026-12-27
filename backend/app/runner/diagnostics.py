"""根据运行状态和白名单异常格式生成可公开的提示，绝不回显原始日志行。"""
import re

from app.runner.repository import load_outcome_flags

REASONS = {
    "RUN_TIMED_OUT": "测试超时。请检查是否等待输入、网络或外部服务，或缩小测试范围后重试。",
    "RUN_CANCELLED": "测试已经取消，可重新运行。",
    "COLLECTION_ERROR": "加载测试时出错。请核对测试文件、项目依赖和导入路径。",
    "NO_TESTS": "没有找到可执行的测试。请确认测试函数以 test_ 开头，或重新选择测试入口。",
    "PROBE_MISSING": "测试进程未能启动记录。请检查运行环境、pytest 和项目配置。",
    "PROBE_INCOMPLETE": "测试进程提前退出。请检查项目的初始化代码和测试依赖。",
    "NODE_RESULT_INCOMPLETE": "部分测试未返回完整结果。请检查测试是否强制退出进程。",
    "JUNIT_INVALID": "未生成完整测试报告。请检查运行目录的写入权限和磁盘空间。",
    "RUNNER_CONFIG_MISSING": "测试配置已失效。请重新检测测试入口。",
    "PATCH_APPLY_FAILED": "补丁与固定版本的源码不匹配，请根据当前版本重新生成。",
}


def explain(runtime, run_id, status, exit_code, flags=None):
    if status == "timed_out":
        return REASONS["RUN_TIMED_OUT"]
    if status in {"interrupted", "cancelled"}:
        return "测试中断，结果不完整。请确认服务已恢复，再重新运行。"
    if flags is None:
        flags = load_outcome_flags(runtime, run_id)
    try:
        with (runtime.artifact_root / "runs" / run_id / "pytest.log").open("rb") as stream:
            log = stream.read(128 * 1024).decode("utf8", "replace")
    except OSError:
        log = ""
    missing = re.search(r"No module named ['\"]([\w.]{1,100})['\"]", log)
    symbol = re.search(r"cannot import name '(\w{1,80})' from '([\w.]{1,100})'", log)
    if symbol:
        name, package = symbol.groups()
        path = (package + "." + name).replace(".", "/") + ".py"
        return (f"加载测试时无法从 {package} 导入 {name}。请核对当前提交中的 {path} 或同名定义。"
                "如果已补交源码，请切换到最新版本。")
    if missing:
        return (f"测试环境找不到模块 {missing[1]}。项目内模块请检查是否已提交，"
                "第三方依赖请安装到平台使用的测试环境中。")
    if "SyntaxError:" in log or "IndentationError:" in log:
        lines = re.findall(r'([\w.-]{1,80}\.py)"?, line (\d{1,7})', log)
        where = f"{lines[-1][0]} 第 {lines[-1][1]} 行" if lines else "项目或测试源码"
        return f"{where} 存在语法或缩进错误。请修正并提交后切换到新版本。"
    if "FileNotFoundError:" in log:
        return "测试初始化缺少文件。请检查配置、数据文件和资源是否已提交，并核对测试工作目录。"
    if "PermissionError:" in log:
        return "测试无法访问所需文件。请检查文件占用和临时目录的读写权限。"
    if exit_code == 4:
        return "pytest 启动失败。请检查测试路径、启动参数及 conftest.py 的导入依赖。"
    if exit_code == 5:
        return REASONS["NO_TESTS"]
    return next((REASONS[f] for f in flags if f in REASONS),
                "测试未完整运行，请检查项目依赖和测试入口。可先继续定位源码。")
