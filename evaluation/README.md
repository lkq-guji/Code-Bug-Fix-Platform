# 执行器联调与练习记录

本目录记录验证评测后端的复现方法。当前已完成的是**动态生成练习仓库**，用于验证补丁校验、隔离执行和前后对照；它不属于真实仓库评测结果，也不计入 TiTiler 或正式评测集指标。

## 一键复现

在 `backend` 目录使用团队约定版本的独立虚拟环境：

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe tests\runner\run_demo.py --output var\practice-evidence
```

第一条运行全部接口与执行器测试；第二条在 `backend/var/practice-evidence/` 下新建唯一记录目录并输出 `summary.json`。脚本只写该目录，不覆盖旧记录，不提交临时 Git 仓库、数据库、工作树或日志。`backend/var/` 已被 `.gitignore` 忽略。

## 本机实测记录

2026-12-25 使用 Python 3.13.7 完成练习样本实测，并同时保存 API-10/15 的结构化报告与 Markdown。原始记录位于本机：

`backend/var/practice-evidence/practice-20261225-203354-43700/summary.json`

| 场景 | 实测结果 |
| --- | --- |
| 原始快照基线 `run_89110e6a6fca404a83a1a1b34c41ee64` | `finished`，退出码 1；首页通过，第二页、第三页断言失败，1 通过 / 2 失败 |
| 正确补丁 `patch_2dc2d1511cf04895bb6a32b4849c2bc9`，运行 `run_bd5f46ff12454dc09c1546e206ad7dc9` | 11 项静态检查全部通过；隔离运行 `finished`，退出码 0；3 通过 / 3，原两项失败均转为通过 |
| 修复后仍失败 `patch_4dc104dae9654f6eb0ce1df73b462609`，运行 `run_3335f8a3eaf841a28d5776d71933062e` | 运行正常结束，`finished`；1 通过 / 3。原通过项回归失败，另一项仍失败，`blockers` 含 `REGRESSION` 与 `STILL_FAILING`，轮次判为 `failed` |
| 生产代码与测试断言一起修改 | 执行前整份拒绝，失败项 `diff_format`（一次差异包含两个文件），未创建运行 |
| API-15 冻结套件 `suite_89e34de05726464599a54ec4` | `manifest_hash=27c44aeaf46325dbbaa43f73c2f431c0a42542a53015eef89bed3f5a97468f70`；同一冻结清单导出 `report.json` 与 `report.md` |
| API-10 按最终轮复算 | 套件 1 例，已完成 1；局部测试通过率 1/3；平均修复耗时 5145 ms；影响与回滚覆盖率 0/2（练习轮次未伪造组长说明）；定位指标分母为 0，返回 `null` 并说明原因 |
| 原始目录保护 | 执行前后状态一致；未跟踪草稿仍存在；源码仍为错误实现；无残留工作树 |

练习补丁的业务含义：`offset(page, size)` 原为总是返回 0；正确补丁改为 `(page - 1) * size`。错误补丁故意只在第二页返回预期值并破坏首页，用来验证“测试进程结束”不等于“修复通过”。评测报告按同任务最终轮（错误补丁所在轮）复算，所以局部通过率为 1/3；正确轮与失败轮仍分别保留在运行历史中。这些运行编号只对应上述本机练习数据库，不作为真实仓库证据。`report.json`、`report.md`、完整 `summary.json` 均位于该记录目录。

同日另用团队基准 **Python 3.11.9** 复测。本机原只有 3.13，因此在被 Git 忽略的 `backend/var/toolchains/python311/` 中部署了 python.org 官方嵌入式发行包及私有 `Lib/site-packages`，安装的 `requirements.txt` 锁定版本与 3.13 环境完全相同；路径注入仅用于弥补嵌入式发行包不读取工作目录和 `PYTHONPATH` 的差异，不写入平台源码。最终一轮 Python 3.11.9 全量测试 `52 passed in 68.50s`，`pip check` 无冲突；独立练习记录为 `backend/var/practice-evidence-py311/practice-20261225-203343-53900/summary.json`，基线 `run_84d5479fa7fa4587bbbabcc774b3bd4a`（1/3）、正确补丁 `patch_7aa5e3dabd3140e681549568a6396b78` / `run_2098ba56829a4b4f815dded3e14eeef2`（3/3）、错误修复 `patch_c51ddd21e594441fb3554335539a23ac` / `run_4f14a8cb363e4f9f80cf0b932c32b11e`（1/3），报告套件 `suite_0f6ea6d43f3d405fa4809d0f`（`manifest_hash=87ebee66aed56fb0125cce7c0301549c475087367ac22b021d193e59da0e648f`，局部测试 1/3、平均耗时 4634 ms、覆盖率 0/2），无残留工作树。团队正式联调仍应在成员机器按 README 用 Python 3.11 建立标准 `.venv` 并记录该环境路径。

## 受信执行配置

服务端配置在 `PLATFORM_RUNNER_CONFIG` 指向的 JSON（默认 `backend/var/runner/config.json`，文件不存在也可启动，但 API-07 不会猜测路径或命令）。格式示例见 [runner.config.example.json](runner.config.example.json)：

```json
{
  "roots": {"practice": "D:/path/to/authorized/root"},
  "profiles": {
    "page": {
      "python": "D:/path/to/target-repo/.venv/Scripts/python.exe",
      "pytest_args": ["-q", "tests/test_page.py"],
      "timeout_seconds": 180
    }
  }
}
```

- `roots`：`root_key` 到本机授权根目录的白名单。数据库 `repositories.relative_path` 拼接后必须仍在该根目录内。
- `python`：目标仓库自己的虚拟环境解释器绝对路径；基线与补丁使用同一解释器。
- `pytest_args`：直接传给 `python -m pytest` 的参数数组。测试入口由服务端登记，页面只传 `profile` 别名。
- `timeout_seconds`：单次进程及子进程上限。正式默认 180 秒，练习测试会用较短值复现超时。
- `PLATFORM_RUNNER_DATA_DIR` 指向本地库外制品根；默认是 `backend/var/runner`。其中 `worktrees/` 只放本进程登记的 detached 工作树，`artifacts/` 放补丁、JUnit、脱敏日志与探针，`outcomes/`、`cleanup/` 为内部恢复元数据。

## 交接给组长的调用约定

1. 组长把已确认的 `Snapshot`、`allowed_paths`、`TargetSymbol` 与统一差异传给 `app.runner.validation.validate_patch(...)`。它只在临时 detached worktree 中应用，不写原目录。
2. 通过后调用 `app.runner.repository.persist_validation(db, runtime, attempt_id, result, diff)`：原始差异写入库外制品，`artifacts`、轮次 `patch_id` 与 `checks` 绑定到同一 `attempt_id`。新制品默认获得服务端不透明编号；组长已有编号时可在校验时传 `patch_id=` 沿用。失败结果不登记为可执行制品。
3. 基线与补丁运行前必须满足：索引 `ready`；任务已通过 `prepare_baseline(snapshot, profile)` 冻结基线；轮次绑定的检查全部通过；差异制品摘要吻合；当前固定提交上的重新核验仍通过。任一不满足，API-07 返回 `409 PATCH_BLOCKED`，不写运行记录。
4. API-07 返回 `202` 和 `queued`；同请求键重试返回首次 `run_id` 的当前状态，同键不同载荷为 `409 KEY_REUSED`；同轮次已有 `queued/running` 时，新键复用该运行。未知轮次为 `404 ATTEMPT_UNKNOWN`，未知运行为 `404 RUN_UNKNOWN`。
5. API-08 的 `finished` 只表示测试进程与报告正常结束。`blockers`、`passed/total` 和 `attempts.status` 另行判断是否允许提交；缺失补 `missing`、耗时 `null`，不剔除分母。任务取消或中断后的迟到结果不得推进其状态。
6. **运行中取消**：组长先按 API-14 的业务规则在事务中把任务置为 `cancelling` 并增加版本号，再调用 `request.app.state.runner.request_cancel(run_id)`。排队或执行中的子进程树会被终止，工作树随即清理；API-08 进入 `interrupted`，`blockers` 同时含 `RUN_INTERRUPTED` 与 `RUN_CANCELLED`。执行器不会替组长把任务改成 `cancelled`，也不会把已取消任务推进为 `passed/review/failed`；组长在确认运行已清理后可完成取消状态。对该运行再次请求取消返回 `False`，不会误伤后续运行。

当前主仓库没有登录实现，执行器暂时把 `request.state.actor` 缺省为 `local`；组长接入会话后若设置该属性，请求键和操作者会自动按真实身份隔离。

## 校验、执行与报告范围

- **静态校验**：单个已授权生产 `.py` 文件；拒绝测试/配置、第二文件、绝对路径、上级目录、反斜杠、改名、新增、删除、模式、二进制和不可解析扩展头；增删合计最多 120 行。应用后以 Git 实际文件集合、模式、增删计数和空白检查复核，再检查 AST、目标限定名和全部新增行/删除行的函数边界。
- **隔离执行**：每个基线、校验和补丁运行均从固定提交创建独立 detached worktree；参数数组调用子进程，不拼 shell；清空继承环境后只保留系统必要变量，移除模型/GitHub 凭据和用户 site-packages，禁用 pytest 插件自动加载。探针按完整 `node_id` 记录 setup/call/teardown 并增量原子落盘，JUnit XML 为独立可复核报告；报告缺失或损坏、收集失败、零测试和异常退出均不判通过。超时和取消以 0.1 秒间隔检查并终止整个进程树。
- **恢复与归属**：每个工作树在 `worktrees/` 外写入随机归属记录，正常清理后删除。应用启动时先把数据库中遗留的 `queued/running` 标为 `interrupted`，再只回收有归属记录、位于受控根且源仓库仍在白名单内的孤立工作树；校验失败或清理失败保留现场并写入 `cleanup/`。不会按目录名猜测删除用户文件或其他任务目录。
- **评测清单 API-15**：只验证并冻结本仓库任务、`truth_ref` 引用和来源类型；不读取参考答案正文，不将 `truth_ref` 写入报告。`manifest_hash` 覆盖仓库版本及按 `case_id` 排序的用例字段。
- **评测报告 API-10**：JSON 与 Markdown 共用同一 `SuiteReport` 和 `Metric` 计算。`local_test_pass_rate` 按冻结节点总数统计；`mean_resolution_time_ms` 仅使用具备任务起止时间的终态记录；`impact_rollback_coverage` 的分母是产生差异的轮次；定位 IoU 与首位函数命中率因尚无冻结的预测和人工标注输入，返回 `value: null` 并说明原因。空分母全部为 `null`。
- **库外制品**：差异、JUnit、脱敏日志按相对路径登记 `sha256`。日志与有效 JUnit 在落盘前清除本机路径、常见令牌和主机名；探测报告损坏的 JUnit 不登记为证据。报告只引用相对制品路径，不包含本机绝对目录、原始令牌或参考答案。

## 仍待联调或未完成

- 真实 TiTiler 副本的缺陷提交、局部测试配置、允许文件/函数和人工标注清单尚未确认；当前没有真实仓库实测结论。
- 本机只有 Python 3.13.7，以上结果均为 3.13 实测；正式联调前须用 Python 3.11 建独立虚拟环境复测并记录依赖与结果。
- 普通子进程已做环境清理、插件隔离和超时终止，但还没有 Windows 低权限账户、文件系统 ACL 或网络防火墙级沙箱；只能运行经过审查的测试项目，不能把当前执行器当作恶意代码安全边界。
- 定位正确率、首位命中率需要组长提供冻结的预测与人工标注；落库前只能标为不可计算，不能填成 0% 或目标值。
- 当前未提交、未推送。共享代码前需与组长确认 `feature/runner` 的差异范围。
