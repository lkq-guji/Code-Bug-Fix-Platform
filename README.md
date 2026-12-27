# 真实仓库智能缺陷定位与修复平台

[真实 DeepSeek 验收与发布记录](docs/真实模型与草稿PR验收.md) · [TiTiler 草稿 PR #1](https://github.com/lkq-guji/titiler/pull/1)。真实模型生成一轮，静态检查 11/11，目标测试 2/2。平台联调分支为 `integration/core-pr1`。

**本地联调版 · 工程版本 0.3.0**。15 个编号接口已接线。可先跨目录只读定位，再冻结单模块，按需采集真实 pytest 基线，再从本地候选进入差异审阅、隔离回归、人工审批和评测。仅对可信仓库执行测试。

[从零复现与答辩](docs/验收与答辩.md) · [评测和失败分析](docs/评测与失败分析.md) · [组长记录与交付核对](docs/组长工作记录.md) · [录屏](docs/验收演示.mp4)

在「修复任务」左侧点「删除」，核对问题与编号后确认。维护者可在「已删除」中恢复任务。删除只影响共享历史列表，保留代码、轮次和评测报告。定位、生成、测试和取消期间请等待操作结束。

## 1. 启动开发环境

使用 Git、Python 3.11 和 Node.js 22.12+（含 npm）。以下示例使用 Windows PowerShell。先确认当前分支含有 `backend/app/indexing/analysis.py`，且 `frontend/package.json` 的版本为 `0.3.0`。

首次获取工程时在父目录运行以下命令。已有本地副本可直接进入项目根目录。

```powershell
git clone https://github.com/lkq-guji/Code-Bug-Fix-Platform.git
Set-Location -LiteralPath .\Code-Bug-Fix-Platform
git status -sb
git branch -avv
python --version
node --version
```

组员联调验收请检出 `integration/core-pr1` 分支，并按本文准备本机配置和目标仓库。使用交付副本时先确认存在 `backend/app/agent/workflow.py`。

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

打开 [桌面工作台](http://127.0.0.1:5173/)，选择本机仓库后填写现象，点击「全仓库定位」。选「按推荐位置开始修复」会自动带入目录、源码位置和原问题。预期行为可直接写进描述。修复失败可点「带着原问题重新全仓库定位」。也可以打开「试用示例」。通过 python -m app 启动的本机单人模式允许本机使用者以维护者身份访问已配置的仓库根。该模式仅面向可信单人环境。普通 ASGI 入口默认关闭单人模式，仍提供账户 API。

| 访问入口 | 用途 |
| --- | --- |
| [仓库工作台](http://127.0.0.1:5173/) | 登记仓库、选择模块、重开快照、浏览和导出清单 |
| [后端健康检查](http://127.0.0.1:8000/api/v1/health) 与 [前端代理检查](http://127.0.0.1:5173/api/v1/health) | HTTP 200，版本 0.3.0，数据库正常，结构版本 1，共 16 张表 |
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

1. 在「试用示例」核对可编辑的描述后点「开始定位」，点击「查看源码」跳转到函数。若要手动接入，选根别名 `course`，输入相对路径 `titiler` 和上面的完整提交号。页面显示提交、当前工作区分支、文件及测试分布。存在未提交修改时会提示。
2. 手动接入时核对选中的模块 `src/titiler/core/titiler/core` 和测试配置 `titiler_rendering`。点「确认分析范围」。该版本有 23 个许可源文件，测试目录 `src/titiler/core/tests` 只读。
3. 从「模块源码」打开 `utils.py`，在「文件结构」点 [render_image](https://github.com/developmentseed/titiler/blob/26a4b4537b0b4c365a9fa4a70a2f19ea0dde71fe/src/titiler/core/titiler/core/utils.py#L59)。应高亮第 59 行。刷新当前标签页会恢复文件和行号，回到首页可从「历史记录」重开。
4. 点「查看范围」核对完整提交与范围编号。点「导出分析范围」下载 JSON。清单包含 `snapshot`、`module`、`profile`、`allowed_paths`。其中 `snapshot` 直接使用 [执行器的 Snapshot 模型](backend/app/runner/contracts.py)。跨机器以提交号、模块、测试配置和许可路径核对，各自使用本地的资源编号。导出操作不会启动任何测试。
5. 配好执行器并在授权根中准备好 titiler-alpha（507a96c）后，首页会优先使用带回归测试的版本。点击「进入修复任务」后采集测试基线，确认问题、候选与差异后再运行测试。详见[桌面复测记录](evaluation/evidence/desktop-check.md)。

### 本机写入与远端发布

在「测试结果」页核对文件，全部通过且无阻断后点击「应用到本地仓库」并确认。本机仅替换本轮目标文件，不自动暂存、提交或推送。未改变 HEAD、暂存状态和文件内容时可在同一位置撤销。源码页始终展示固定提交。已配置目标与 GitHub 令牌时才出现独立的草稿 PR 操作。

### 从仓库开始体验

首页「我的仓库」支持按名称搜索、列表内滚动和上下翻页。授权根下的独立普通 Python 文件夹首次点击会创建本地 Git 仓库和 main 初始提交，不上传。已有仓库只读取指定提交，不暂存或提交个人改动。选择模块后自动打开「读懂代码」，可按文件查看文档说明、函数和调用点。静态扫描只提示风险，需核对真实行为。只有点击运行才会在本机执行可信仓库代码，临时工作树不能隔离恶意代码。

- 完整本地体验选择 `titiler-alpha` 的 `507a96c`，确认 `src/titiler/core/titiler/core` 后点「用测试找问题」。运行修复前测试或读取已有结果，用失败记录填写问题并查找函数。选 `render_image`，点击「载入示例补丁（无需 AI）」和「检查补丁」，核对后确认运行。预期从 1/2 到 2/2。示例补丁来自 `evaluation/evidence/success.diff`。评测样本编号为 `alpha`。远端 PR 另需发布权限和审批。
- 配置通用 pytest 环境后，无测试仓库直接点击「运行修复前测试」。有测试但没有匹配入口时，仍可自动查找测试。平台优先寻找邻近项目测试。没有测试时，在修复前后的临时副本中从同一原始版本生成语法检查，并为文档明确给出单一整数范围的部分 validate_ 函数试验上下界及越界值。支持从函数说明的 >>> 调用和下一行字面量期望值生成示例测试。生成结果单独统计，支持报告、本地应用与撤销，以及明确授权后创建标注来源的草稿 PR。业务依赖和外部服务仍可能影响运行。
- 本机同时备有 `software-test-source`、`titiler-alpha` 及对应测试环境时，在 frontend 下设置环境变量 `EXPERIENCE_TEST=1` 后运行 `npm.cmd run test:browser` 可以用临时数据库复核这两条路径。

### 模块分析与本地语义检索

基础环境提供符号列表、Jedi 静态绑定分析、NetworkX 调用图和 BM25。要启用中英文向量检索，在 `backend` 下执行以下命令，完成后重启后端。

```powershell
.\.venv\Scripts\python.exe -m pip install -r semantic.txt
.\.venv\Scripts\python.exe -m app.indexing.install_model
```

脚本将 [多语 E5 的固定版本](https://huggingface.co/Xenova/multilingual-e5-small/tree/761b726dd34fb83930e26aab4e9ac3899aa1fa78) 保存到 `backend/var/e5` 并校验两个文件，下载约 135 MB。检索在本机执行。模型及 Chroma 内存集合不提交。未安装模型时，页面提示仅使用词项和明确栈帧。

1. 在冻结后的源码页点击「模块分析」，搜索 `render_image`，展开「调用者」。点击 `TilerFactory.tile.tile` 可跳到 `factory.py` 第 955 行。可配置的回调标为待复核，仅凭同名不能确认运行时目标。
2. 切到「定位问题」，输入“16 位图像自动导出 PNG 和 JPEG 切片，透明边缘发黑”，预期行为填“转换为 8 位”。可补充 `仓库相对路径:行号` 或 Python traceback。只在本次请求中解析，不写入任务库。
3. 对照候选的词项名次、语义名次、栈帧标记与证据片段。点击标题打开定义，点击片段行号直达证据。切片按父符号去重，两路各取前 20，按 `Σ 1/(60+名次)` 融合，缺席贡献为零，同分优先明确栈帧，再按相对路径和行号排序。最多显示三个候选，得分不代表修复成功概率。

只读接口为 `POST /api/v1/indexes/{index_id}/analysis`，要求同源会话及防伪串。使用 POST 避免问题和栈文本进入 URL。模式 `symbols` 接受 `query`、`offset`，每页 30 个定义。模式 `locate` 必填 `query`，可选 `expected`、`stack`。仅分析许可源码，解析失败文件单列。调用图只覆盖静态可解析和部分可推断的动态调用，不能替代运行时跟踪。

### 其他本机仓库与账户

- 将已审查的 Python 项目或本地 Git 仓库放入平台仓库同级的 `target-repos`。例如 `target-repos/examples/shop` 对应 `course` 和 `examples/shop`。引用可用 `HEAD`、分支、标签或提交号。普通项目首次使用 HEAD，按 .gitignore 和敏感信息规则筛选 Python 源码、测试和常用配置。数据、静态资源等未纳入时，请自行补充提交。根目录的 Python 文件也可定位。
- 原始提交和本机对象必须保留。快照保存提交号与范围，不复制整个项目。未提交的文件、隐藏目录、构建产物、疑似凭据文件、二进制文件和超过 512 KiB 的单文件不纳入许可清单。一次最多读取 1200 个候选文件、合计 16 MiB。含符号链接的模块需改选无链接的子目录。
- [分页练习](evaluation/README.md) 使用独立的 `page` 配置。示例 JSON 的占位编号不能直接用来访问仓库。普通测试目录可选 `pytest`。正式运行还需配置 runner 同名入口。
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

后端模块路径以 `backend/app/` 为起点。[应用入口](backend/app/main.py) 已注册双方路由。组员代码取自 [PR #1](https://github.com/lkq-guji/Code-Bug-Fix-Platform/pull/1) 的 `10c9ccc`，保留组长已有会话、工作台及 SQLite 结构。前端通过 [RepairDesk](frontend/src/views/RepairDesk.vue) 调用双方接口。

| 交接点 | 约定 |
| --- | --- |
| [补丁校验](backend/app/runner/validation.py) | 组长调用 `validate_patch(snapshot, allowed_paths, target_symbol, diff)`，返回 `ValidationResult`，校验项供 API-06 显示 |
| [测试基线](backend/app/runner/pytest_runner.py) | `prepare_baseline(snapshot, profile)` 返回 `Baseline`。按完整 pytest 节点名冻结清单，测试配置名由服务端解析 |
| [API-07](backend/app/api/runs.py) | `POST /api/v1/attempts/{attempt_id}/runs`，以补丁编号和配置名启动验证，返回 202 |
| [API-08](backend/app/api/runs.py) | `GET /api/v1/runs/{run_id}`，按基线返回结果，漏测标 `missing`，新增节点单列 |
| [API-10](backend/app/api/reports.py) | `GET /api/v1/reports/{suite_id}?format=json`，`format=md` 时下载 UTF-8 Markdown，错误仍为 JSON |
| [API-15](backend/app/api/reports.py) | `POST /api/v1/suites`，冻结评测清单。只传标注引用，真实答案与模型隔离 |

## 4. 统一接口约定

所有业务路径都以 `/api/v1` 开头，JSON 采用 UTF-8。会话和预览辅助路由不占用 15 个业务接口的编号。

| 场景 | 调用和结果 |
| --- | --- |
| 本机单人模式 | 同源 POST /sessions/local 自动建立或恢复会话，前端在会话失效时原地重试一次 |
| 账户 API | `GET /sessions/setup` 查询建号和登录状态，首次 `POST /sessions/setup`，之后 `POST /sessions`。登录成功返回角色、根别名和防伪串 |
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

### 正式修复

| 编号 | 路径与行为 |
| --- | --- |
| 辅助 | `POST /indexes/{index_id}/prepare` 明确采集基线，API-11 返回状态和节点。未就绪前 API-03、12 返回 409 |
| 12 | `GET /indexes/{index_id}/symbols` 支持 q、symbol_id、cursor、limit，含引用行和待复核提示 |
| 03、04、13 | `POST /tasks` 传 index_id、issue、expected 和可选 stack。按 `GET /tasks/{task_id}` 重开，`GET /tasks?repo_id=…` 支持 status 与分页 |
| 05、06 | `POST /tasks/{task_id}/attempts` 传 candidate_id、version。可选人工 diff，重试追加 previous_attempt_id 和 reason。用 `GET /attempts/{attempt_id}` 审阅 |
| 14 | `POST /tasks/{task_id}/cancel` 绑定 version 和 reason，运行中通知执行器，阻止后续发布 |
| 09 | `GET /publication-targets` 查看目标。向 `POST /attempts/{attempt_id}/pull-requests` 提交 patch_id、run_id、base_revision、version、target、confirmed 布尔真值。仅创建草稿，不自动合并 |

API-03 和 05 在请求中完成定位或生成后返回 202。07 在后台执行，08 可轮询。07、15 使用维护者会话，08、10 支持授权根内只读访问。准备基线的辅助请求使用会话和 CSRF，按索引状态去重。模型和 GitHub 变量见 [配置模板](backend/.env.example)，不得放入前端。执行器配置及验收命令见 [验收说明](docs/验收与答辩.md)。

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

[后端隔离测试](backend/tests/test_workspace.py) 用临时 Git 项目检查中文路径、分支移动、未提交修改、越权、并发重试、重启、语法异常和冻结清单。[浏览器回归](frontend/tests/workspace.spec.ts) 通过真实 Vite 代理打开本机工作区、登记 TiTiler、检查 23 个文件、定位第 59 行、刷新、下载清单、检查会话失效后恢复。两者都不会执行目标仓库的 pytest 基线。

1. 修改接口字段时，先改对应 Pydantic 模型和测试，在 `frontend` 下执行 `npm.cmd run api:sync`，一起提交生成的 `src/api/schema.d.ts`。不要手动改生成文件。
2. 后端依赖范围在 `backend/requirements.in`，更新时按 `requirements.txt` 顶部的 uv 命令重建锁定版本。前端提交 `package.json` 与 `package-lock.json`。安装已有版本只需 pip 和 npm。
3. 新增代码用中文说明字段含义、输入单位、调用关系、条件与异常。提交说明关联需求编号和实际验证结果，组员分支完成自测后交组长集成。

### 修复前测试无法启动时

先看提示中的模块和文件。项目缺少本地源码时，请核对所选提交是否包含该文件。补齐并提交后，点击「切换到最新版本」，核对模块，再点「运行修复前测试」。原问题描述和旧记录会保留。「重试旧版本」仍使用原提交，适合在补装依赖后复测。只想查代码时可点「继续定位问题」。

测试初始化中断时，平台无法给出通过率。若测试已经运行并给出了失败用例，可从失败用例继续定位。

### 首次接入的源码完整性

普通目录首次建仓时，平台检查能静态识别的本地导入。被忽略、过大或含敏感内容的必要模块可能阻止接入。检查提示文件，将真实凭据移至外部配置，复查忽略规则后重试。动态导入和第三方依赖仍需运行验证。

仅当 README.md 单独列出的登录值与 Python 字典 login_password 的值一致时，筛查才对该字段作例外处理。其他凭据仍按规则检查。请勿把真实密码写入说明文件。已有 Git 仓库的缺失文件需要人工核对后提交，平台不会自动补交。
