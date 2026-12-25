# 真实仓库智能缺陷定位与修复平台

本项目面向真实 Python 仓库，计划把模块索引、缺陷定位、人工确认、补丁校验和隔离回归串成可追溯的修复流程。

**当前版本 0.1.0 供双人并行开发。** 联调工作台从 FastAPI 读取数据库健康状态和 15 个业务接口的实时定义。可以搜索接口、按职责筛选、查看参数和复制路径。组长的仓库、索引、定位与发布接口仍返回 `501 NOT_IMPLEMENTED`；组员的 **API-07、08、10、15** 已接入真实 SQLite、请求键去重、受信配置、detached Git worktree、pytest 完整节点对照、超时回收与 JSON/Markdown 报告导出。登录、模型调用、真实仓库索引与 PR 发布仍待后续接入。首次运行健康检查和联调页无需令牌、模型或被测仓库；实际启动隔离测试前须按 [执行器联调说明](evaluation/README.md)登记本机受信配置。

## 从新克隆启动

使用 Git、Python 3.11 和 Node.js 22.12+（含 npm）。以下命令适用于 Windows PowerShell，先在准备存放项目的目录执行。

```powershell
git clone https://github.com/lkq-guji/Code-Bug-Fix-Platform.git
Set-Location -LiteralPath .\Code-Bug-Fix-Platform
git status -sb
python --version
node --version
```

组员从新克隆的 `main` 创建个人分支 `git switch -c feature/runner`。组长新克隆时执行 `git switch --track origin/feature/core`。已有本地分支时用 `git switch 分支名` 切换。分支切换前先检查工作区。

### 窗口一 · 后端

从项目根目录执行。若 `python --version` 不是 3.11，创建环境时改用 `py -3.11 -m venv .venv`。

```powershell
Set-Location -LiteralPath .\backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m app
```

服务首次启动会创建 [SQLite 结构](backend/app/storage/schema.sql)，默认文件为 `backend/var/platform.sqlite3`。再次启动会核对结构和版本，保留已有记录。若结构不符，先确认文件和分支，备份后再迁移。要临时使用空库，可将 `PLATFORM_DB_PATH` 指向一个新的文件。

### 窗口二 · 前端

另开 PowerShell，从同一个项目根目录执行。

```powershell
Set-Location -LiteralPath .\frontend
npm.cmd ci
npm.cmd run dev
```

打开 [联调工作台](http://127.0.0.1:5173/)，应能看到平台在线、数据库正常及接口列表。选择「验证评测」可查看组员的四个接口。停止服务时在相应窗口按 `Ctrl+C`。再次启动只需执行两个窗口各自最后一条命令。

| 访问入口 | 验证内容 |
| --- | --- |
| [后端健康检查](http://127.0.0.1:8000/api/v1/health) | HTTP 200，`status` 和 `database` 均为 `ok`，结构版本 1，16 张表 |
| [前端代理检查](http://127.0.0.1:5173/api/v1/health) | 与后端返回相同的 `data`，每次请求的编号独立 |
| [交互文档](http://127.0.0.1:8000/docs) | 查看请求模型及目标响应，试发验证请求 |
| [OpenAPI](http://127.0.0.1:8000/openapi.json) | `operationId` 如 `api_07`，`x-owner` 标识分工，`x-stage: reserved` 标识预留 |

### 可选的本机配置

默认环境无需复制配置。需要覆盖时，将 [后端模板](backend/.env.example) 复制为 `backend/.env`，将 [前端模板](frontend/.env.example) 复制为 `frontend/.env.local`。重启对应服务使配置生效。

| 变量 | 默认值 | 用途 |
| --- | --- | --- |
| `PLATFORM_DB_PATH` | `var/platform.sqlite3` | 相对路径以 `backend` 为起点，也支持绝对路径 |
| `PLATFORM_PORT` | `8000` | `python -m app` 监听的本机端口 |
| `PLATFORM_RUNNER_CONFIG` | `var/runner/config.json` | 受信仓库根目录与测试配置别名映射；文件不存在时不会自行猜测路径 |
| `PLATFORM_RUNNER_DATA_DIR` | `var/runner` | 隔离工作树、库外制品、探针结果和清理记录的本地目录 |
| `VITE_API_TARGET` | `http://127.0.0.1:8000` | Vite 将 `/api/`、`/docs` 和 `/openapi.json` 转到该地址，端口应与后端一致 |

前端端口被占用时可用 `npm.cmd run dev -- --port 5174`。本地配置、真实标注、目标仓库、虚拟环境、数据库与运行制品不提交。`VITE_` 变量会暴露给浏览器，只放公开配置。

## 分工与代码入口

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

## 统一接口约定

- HTTP JSON 采用 UTF-8。写请求必须带 `Idempotency-Key`，8～96 个非空白字符，同次重试复用原键。标识、公共响应见 [domain/common.py](backend/app/domain/common.py)，验证模块的快照、目标、校验和基线见 [runner/contracts.py](backend/app/runner/contracts.py)。
- 成功时调用 `success(request, data)`。业务错误抛出 `ApiError`，统一异常处理返回 `request_id`、`error.code`、`error.message`、`error.retryable` 和可选的 `error.field`。响应头 `X-Request-Id` 与正文编号一致。异常信息不应包含本机路径、原始凭据或源代码。
- 通过 [get_db](backend/app/api/common.py) 注入请求级 SQLite 连接，使用 `with db:` 控制写事务。后台任务独立打开并关闭连接。事务中不等待模型或测试进程。
- 接入业务时替换 `pending()`、更新路由阶段及相应测试。保持 `operation_id` 和 `x-owner` 稳定，前端按它们匹配编号与分工。

在仓库根目录用下面的请求验证 API-07，无需创建真实任务。

```powershell
'{"patch_id":"p1","profile":"page"}' | curl.exe -i -H "Content-Type: application/json" -H "Idempotency-Key: run-a1-001" --data-binary "@-" http://127.0.0.1:8000/api/v1/attempts/a1/runs
```

默认空库中不存在 `a1`，当前返回 `404 ATTEMPT_UNKNOWN`；去掉请求键返回 `422 VALIDATION_ERROR`。这两次请求均不会执行补丁。可执行的真实练习样本与完整配置格式见 [执行器联调说明](evaluation/README.md)。

## 测试与契约更新

在项目根目录执行。后端测试使用临时库。前端类型检查通过项目内的 Python 虚拟环境读取模型，无需启动服务。

```powershell
Push-Location -LiteralPath .\backend
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe tests\runner\run_demo.py --output var\practice-evidence
Pop-Location
Push-Location -LiteralPath .\frontend
npm.cmd run api:check
npm.cmd run build
Pop-Location
git diff --check
```

1. 修改接口字段时，先改对应 Pydantic 模型和测试，在 `frontend` 下执行 `npm.cmd run api:sync`，一起提交生成的 `src/api/schema.d.ts`。不要手动改生成文件。
2. 后端依赖范围在 `backend/requirements.in`，更新时按 `requirements.txt` 顶部的 uv 命令重建锁定版本。前端提交 `package.json` 与 `package-lock.json`。安装已有版本只需 pip 和 npm。
3. 新增代码用中文说明字段含义、输入单位、调用关系、条件与异常。提交说明关联需求编号和实际验证结果，组员分支完成自测后交组长集成。
