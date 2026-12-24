# 真实仓库智能缺陷定位与修复平台

**0.2.0 · 仓库登记与模块解析**。维护者可在网页登记本机 Git 仓库，固定一次提交，选择 Python 模块，查看许可清单、只读参考和排除项。点选类或函数可跳转到带行号的只读源码。预览从 Git 对象读取，不切换分支，也不执行目标项目。

当前可独立验收 FR-01、FR-02 和 FR-04 中的单文件解析。API-02 冻结范围后返回 `202 queued`。测试基线、完整索引和跨文件检索仍待接入，API-03 与 API-12 对未就绪的索引返回 `409 INDEX_PENDING`。补丁生成、隔离回归、评测及发布尚未上线。

## 1. 启动开发环境

使用 Git、Python 3.11 和 Node.js 22.12+（含 npm）。以下示例使用 Windows PowerShell。先确认当前分支含有 `backend/app/indexing/workspace.py`，且 `frontend/package.json` 的版本为 `0.2.0`。只含初始工程的提交不能运行本页描述的预览功能。

首次获取工程时在父目录运行以下命令。已有本地副本可直接进入项目根目录。

```powershell
git clone https://github.com/lkq-guji/Code-Bug-Fix-Platform.git
Set-Location -LiteralPath .\Code-Bug-Fix-Platform
git status -sb
git branch -avv
python --version
node --version
```

组长在已有分支用 `git switch feature/core`。若远端已发布对应版本而本机还没有该分支，用 `git switch --track origin/feature/core`。组员从双方确认的基准提交创建 `feature/runner`，已有分支直接切换。切换前先核对工作区和未提交改动。

### 窗口一 · FastAPI

从项目根目录执行。若 `python` 指向其他版本，改用 `py -3.11 -m venv .venv`。

```powershell
Set-Location -LiteralPath .\backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m app
```

首次启动按 [SQLite 结构](backend/app/storage/schema.sql) 建库，默认文件为 `backend/var/platform.sqlite3`。再次启动核对结构并保留已有记录。结构不符时先备份并确认文件、分支和版本。可用新的 `PLATFORM_DB_PATH` 隔离测试。

### 窗口二 · Vue 工作台

另开 PowerShell，从项目根目录执行。

```powershell
Set-Location -LiteralPath .\frontend
npm.cmd ci
npm.cmd run dev
```

打开 [仓库工作台](http://127.0.0.1:5173/)，首次使用创建本机维护者，用户名用字母、数字、下划线或短横线，口令为 8 至 256 个字符。没有预设密码，无需 GitHub 令牌或模型密钥。服务重启后重新登录。停止时在两个窗口分别按 `Ctrl+C`，再次启动只需执行各窗口最后一条命令。

| 访问入口 | 用途 |
| --- | --- |
| [仓库工作台](http://127.0.0.1:5173/) | 登记仓库、选择模块、重开快照、浏览和导出清单 |
| [接口联调](http://127.0.0.1:5173/#api) | 查看 15 个业务接口的实时定义、负责人、参数与接入阶段 |
| [后端健康检查](http://127.0.0.1:8000/api/v1/health) 与 [前端代理检查](http://127.0.0.1:5173/api/v1/health) | HTTP 200，版本 0.2.0，数据库正常，结构版本 1，共 16 张表 |
| [交互文档](http://127.0.0.1:5173/docs) 和 [OpenAPI](http://127.0.0.1:5173/openapi.json) | 使用与工作台相同的来源查看模型和调试接口 |

## 2. 用真实仓库演示

选定 [TiTiler 固定提交](https://github.com/developmentseed/titiler/tree/26a4b4537b0b4c365a9fa4a70a2f19ea0dde71fe) 的 FastAPI 核心包。平台、被测项目和后续执行器工作树分别存放。仅浏览源码时无需安装 TiTiler 的依赖。

从平台项目根目录执行以下命令。已有目录时只核对本机对象，不覆盖已有仓库。首次下载需要能访问 GitHub。

```powershell
$revision = '26a4b4537b0b4c365a9fa4a70a2f19ea0dde71fe'
$sample = '..\target-repos\titiler'
if (-not (Test-Path -LiteralPath $sample)) {
    git init $sample
    if ($LASTEXITCODE -ne 0) { throw '无法初始化示例目录' }
    git -C $sample remote add origin https://github.com/developmentseed/titiler.git
    git -C $sample fetch --depth 1 --no-tags origin $revision
    if ($LASTEXITCODE -ne 0) { throw '无法获取固定提交，请检查网络' }
    git -C $sample switch --detach FETCH_HEAD
}
git -C $sample rev-parse --verify "$revision^{commit}"
git --no-optional-locks -C $sample status -sb
```

已有副本缺少对象时先用 `git -C $sample remote get-url origin` 核对目标仓库，再执行 `git -C $sample fetch --depth 1 --no-tags origin $revision`。不需要修改已有工作区或移动当前分支。

1. 在工作台点「刷新」和「登记 TiTiler 示例」。也可以选根别名 `course`，输入相对路径 `titiler` 和上面的完整提交号。页面显示提交、当前工作区分支、文件及测试分布。存在未提交修改时会提示。
2. 核对选中的模块 `src/titiler/core/titiler/core` 和测试配置 `titiler_rendering`。点「冻结范围并预览」。该版本有 23 个许可源文件，测试目录 `src/titiler/core/tests` 只读。
3. 从「模块源码」打开 `utils.py`，在「文件结构」点 [render_image](https://github.com/developmentseed/titiler/blob/26a4b4537b0b4c365a9fa4a70a2f19ea0dde71fe/src/titiler/core/titiler/core/utils.py#L59)。应高亮第 59 行。手机上通过「目录」「源码」「结构」切换。刷新当前标签页会恢复文件和行号，回到首页可从「最近的模块」重开。
4. 点「查看范围」核对完整提交与范围编号。点「导出联调清单」下载 JSON。清单包含 `snapshot`、`module`、`profile`、`allowed_paths`。其中 `snapshot` 直接使用 [执行器的 Snapshot 模型](backend/app/runner/contracts.py)。跨机器以提交号、模块、测试配置和许可路径核对，各自使用本地的资源编号。导出操作不会启动任何测试。
5. 切到「接口联调」，核对 API-01、02、11、12 和验证评测接口。完整索引的阻塞原因可在「查看范围」或 API-11 中查看。

### 其他本机仓库与账户

- 将已审查的本地 Git 仓库放入平台仓库同级的 `target-repos`。例如 `target-repos/examples/shop` 对应 `course` 和 `examples/shop`。引用可用 `HEAD`、分支、标签或提交号。选择包含 Python 生产代码的子目录。
- 原始提交和本机对象必须保留。快照保存提交号与范围，不复制整个项目。未提交的文件、隐藏目录、构建产物、疑似凭据文件、二进制文件和超过 512 KiB 的单文件不纳入许可清单。一次最多读取 1200 个候选文件、合计 16 MiB。含符号链接的模块需改选无链接的子目录。
- [分页练习](evaluation/README.md) 使用独立的 `page` 配置。示例 JSON 的占位编号不能直接用来访问仓库。普通测试目录可选 `pytest`。登记配置仅用于约定范围和后续测试入口。
- 维护者可登记和冻结，评测员只读授权根内的已有结果。在 `backend` 下执行 `.\.venv\Scripts\python.exe -m app.accounts reviewer --role evaluator --root course` 添加评测员，按终端提示输入口令。账户只存放在本机，使用 Argon2 哈希。请妥善保管账户文件。

### 可选的本机配置

默认无需复制配置。按需将 [后端模板](backend/.env.example) 复制为 `backend/.env`，将 [前端模板](frontend/.env.example) 复制为 `frontend/.env.local`。重启对应服务使配置生效。

| 变量 | 默认值 | 用途 |
| --- | --- | --- |
| `PLATFORM_DB_PATH` | `var/platform.sqlite3` | 相对地址以 `backend` 为起点，也支持绝对地址 |
| `PLATFORM_ROOTS` | `{"course":"../../target-repos"}` | 本机授权根别名。浏览器只提交根别名和相对路径 |
| `PLATFORM_ACCOUNTS_PATH` | 用户主目录的 `.code-bug-fix-platform/accounts.json` | 在平台和目标仓库之外保存口令哈希、角色与根别名 |
| `PLATFORM_PROFILES` | `titiler_rendering`、`page`、`pytest` | JSON 映射，配置后整体替换内置值。修改已有配置后需要重新冻结 |
| `PLATFORM_PORT` | `8000` | `python -m app` 监听的本机端口 |
| `VITE_API_TARGET` | `http://127.0.0.1:8000` | 代理 `/api/`、`/docs` 和 `/openapi.json`，保留页面的 Host 和 Origin |

端口被占用时可用 `npm.cmd run dev -- --port 5174`。仅在本机运行单进程服务。同一浏览器请始终使用相同主机名。不要提交本地配置、口令、真实标注、目标仓库、虚拟环境、数据库与运行制品。`VITE_` 变量对浏览器公开。

## 3. 分工与代码入口

| 分支与计划占比 | 负责范围 | 优先修改位置 |
| --- | --- | --- |
| 组长 `feature/core` · 60% | 全部前端、会话、仓库索引、定位、补丁生成、审批发布，API-01～06、09、11～14 | `frontend/src/`、`backend/app/api/core.py`、`domain/core.py`、`indexing/`、`agent/`、`publication/` |
| 组员 `feature/runner` · 40% | 补丁校验、隔离测试、结果对照、评测数据与报告，API-07、08、10、15 | `backend/app/runner/`、`api/runs.py`、`api/reports.py`、`domain/evaluation.py`、`backend/tests/runner/`、`evaluation/` |

后端模块路径以 `backend/app/` 为起点。[应用入口](backend/app/main.py) 已注册双方路由。组员可直接从 [联调样例](evaluation/README.md) 和 [契约测试](backend/tests/runner/test_contracts.py) 开始，先接通 07、08、10，再按接口设计补齐 15。前端调用和展示由组长统一负责。

| 交接点 | 约定 |
| --- | --- |
| [补丁校验](backend/app/runner/validation.py) | 组长调用 `validate_patch(snapshot, allowed_paths, target_symbol, diff)`，返回 `ValidationResult`，校验项供 API-06 显示 |
| [测试基线](backend/app/runner/pytest_runner.py) | `prepare_baseline(snapshot, profile)` 返回 `Baseline`。按完整 pytest 节点名冻结清单，测试配置名由服务端解析 |
| [API-07](backend/app/api/runs.py) | `POST /api/v1/attempts/{attempt_id}/runs`，以补丁编号和配置名启动验证，目标状态 202 |
| [API-08](backend/app/api/runs.py) | `GET /api/v1/runs/{run_id}`，按基线返回结果，漏测标 `missing`，新增节点单列 |
| [API-10](backend/app/api/reports.py) | `GET /api/v1/reports/{suite_id}?format=json`，`format=md` 时下载 UTF-8 Markdown，错误仍为 JSON |
| [API-15](backend/app/api/reports.py) | `POST /api/v1/suites`，冻结评测清单。只传标注引用，真实答案与模型隔离 |

## 4. 统一接口约定

所有业务路径都以 `/api/v1` 开头，JSON 采用 UTF-8。会话和预览辅助路由不占用 15 个业务接口的编号。

| 场景 | 调用和结果 |
| --- | --- |
| 初始化与登录 | `GET /sessions/setup` 查询建号和登录状态，首次 `POST /sessions/setup`，之后 `POST /sessions`。登录成功返回角色、根别名和防伪串 |
| 恢复与注销 | `GET /sessions/current` 恢复，`DELETE /sessions/current` 注销返回 204。Cookie 使用 HttpOnly 与 SameSite=Strict，空闲 30 分钟或服务重启后失效 |
| 工作区 | `GET /workspace` 列出授权快照、模块和可选配置。已有快照用 `GET /repositories/{repo_id}` 重开 |
| API-01 | `POST /repositories` 传 `root_key`、`relative_path`、`ref`，返回 201 和固定提交 |
| API-02 | `POST /repositories/{repo_id}/indexes` 传 `module`、`profile`，返回 202、`scope_id`、`index_id` 和状态 |
| API-11 | `GET /indexes/{index_id}` 查看文件数、阻塞原因与基线状态，未就绪时 `baseline_id` 为 `null` |
| 只读预览 | `GET /indexes/{index_id}/preview` 获取分类和解析结果，追加 `/{file_id}` 读取单文件、定义区间和跳转行号 |
| 联调清单 | `GET /indexes/{index_id}/handoff` 重新核验许可路径，返回版本与范围。测试、配置、排除项及源码正文不进入导出文件 |

- 浏览器请求经过 Vite 同源代理。所有写请求校验 `Origin`。已接入的受保护写操作还需发送 `X-CSRF-Token`，取自本次会话的 `csrf_token`。业务提交另需 `Idempotency-Key`，8～96 个非空白字符。同一请求重试复用键，新操作使用新键。冲突返回 `409 KEY_REUSED`。
- 成功调用 `success(request, data)`。失败抛出 `ApiError`，返回 `request_id`、`error.code`、`error.message`、`error.retryable` 和可选的 `error.field`。响应头 `X-Request-Id` 与正文编号一致。错误不能包含本机路径、原始凭据或源代码。公共模型见 [domain/common.py](backend/app/domain/common.py)。
- [仓库服务](backend/app/indexing/workspace.py) 按请求检查授权根。[写入去重](backend/app/storage/requests.py) 在同一事务中记录结果和请求键。通过 [get_db](backend/app/api/common.py) 注入请求级连接，后台任务独立开关连接，事务内不等待 Git、模型或测试进程。
- 接入业务时替换 `pending()`，同步更新测试、鉴权和 `x-stage`。保持 `operation_id` 和 `x-owner` 稳定。`active`、`partial`、`reserved` 分别表示已接入、部分接入和预留。预留接口只校验契约，返回 501，不执行补丁。

在仓库根目录用下面的请求验证 API-07，无需创建真实任务。

```powershell
'{"patch_id":"p1","profile":"page"}' | curl.exe -i -H "Content-Type: application/json" -H "Idempotency-Key: run-a1-001" --data-binary "@-" http://127.0.0.1:8000/api/v1/attempts/a1/runs
```

当前应返回 `501 NOT_IMPLEMENTED`。去掉请求键应返回 `422 VALIDATION_ERROR`。这两次请求均不会执行补丁。

## 5. 测试与契约更新

在项目根目录执行。后端测试使用临时库。前端类型检查通过项目内的 Python 虚拟环境读取模型，无需启动服务。

```powershell
Push-Location -LiteralPath .\backend
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m pytest -q
Pop-Location
Push-Location -LiteralPath .\frontend
npm.cmd run api:check
npm.cmd run build
Pop-Location
git diff --check
```

安装依赖并按第 2 节准备好同级的 TiTiler 后，在 `frontend` 下运行 `npm.cmd run test:browser`。Windows 默认使用已安装的 Edge，也可设置 `$env:TEST_BROWSER='chrome'` 使用本机 Chrome。测试专用端口为 18078 和 15179。请保持两个端口空闲，测试会自动启动并关闭独立的服务，在系统临时目录创建独立数据库及账户。可在已有开发服务运行时执行。

[后端隔离测试](backend/tests/test_workspace.py) 用临时 Git 项目检查中文路径、分支移动、未提交修改、越权、并发重试、重启、语法异常和冻结清单。[浏览器回归](frontend/tests/workspace.spec.ts) 通过真实 Vite 代理建号、登记 TiTiler、检查 23 个文件、定位第 59 行、刷新、下载清单、切换手机布局并退出。两者都不会执行目标仓库的 pytest 基线。

1. 修改接口字段时，先改对应 Pydantic 模型和测试，在 `frontend` 下执行 `npm.cmd run api:sync`，一起提交生成的 `src/api/schema.d.ts`。不要手动改生成文件。
2. 后端依赖范围在 `backend/requirements.in`，更新时按 `requirements.txt` 顶部的 uv 命令重建锁定版本。前端提交 `package.json` 与 `package-lock.json`。安装已有版本只需 pip 和 npm。
3. 新增代码用中文说明字段含义、输入单位、调用关系、条件与异常。提交说明关联需求编号和实际验证结果，组员分支完成自测后交组长集成。
