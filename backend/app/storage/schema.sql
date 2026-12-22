-- 版本 1，按数据库说明书 2-4 定义。由初始化模块在同一事务内执行。

-- 登记固定提交。工作区状态只作提示，同一提交重复登记时复用快照。
CREATE TABLE repositories (
  repo_id TEXT PRIMARY KEY NOT NULL,  -- 仓库快照标识
  root_key TEXT NOT NULL,  -- 本机允许访问的根目录别名
  relative_path TEXT NOT NULL,  -- 相对路径
  revision TEXT NOT NULL,  -- 完整提交号
  dirty INTEGER NOT NULL CHECK(dirty IN (0,1)),  -- 登记时原工作区是否有未提交改动
  UNIQUE(root_key, relative_path, revision)
);

-- 按快照、模块、测试配置与配置摘要复用索引。
CREATE TABLE indexes_registry (
  index_id TEXT PRIMARY KEY NOT NULL,  -- 索引标识
  repo_id TEXT NOT NULL REFERENCES repositories(repo_id),  -- 仓库快照标识
  scope_id TEXT NOT NULL,  -- 可写范围标识
  module TEXT NOT NULL,  -- 目标模块
  profile TEXT NOT NULL,  -- 已登记的测试配置名
  status TEXT NOT NULL,  -- 当前处理状态
  config_hash TEXT NOT NULL,  -- 索引、模型与测试配置摘要
  UNIQUE(repo_id, module, profile, config_hash)
);

-- 函数和类的定义范围使用闭区间，跳转时据此定位源码。
CREATE TABLE symbols (
  symbol_id TEXT PRIMARY KEY NOT NULL,  -- 符号标识
  index_id TEXT NOT NULL REFERENCES indexes_registry(index_id),  -- 索引标识
  path TEXT NOT NULL,  -- 源文件相对路径
  qualified_name TEXT NOT NULL,  -- 符号限定名
  line_start INTEGER NOT NULL,  -- 定义起始行（从 1 开始）
  line_end INTEGER NOT NULL,  -- 定义结束行（含本行）
  CHECK(line_start>0 AND line_end>=line_start)
);

-- 有向引用边由调用者指向被调用者。
CREATE TABLE refs (
  ref_id TEXT PRIMARY KEY NOT NULL,  -- 引用标识
  caller TEXT NOT NULL REFERENCES symbols(symbol_id),  -- 调用者符号
  callee TEXT REFERENCES symbols(symbol_id),  -- 被调用符号，动态分派时可为空
  line INTEGER NOT NULL,  -- 调用点行号
  col_start INTEGER NOT NULL DEFAULT 0 CHECK(col_start>=0),  -- 调用点起始列
  kind TEXT NOT NULL,  -- 记录类型
  confidence REAL NOT NULL CHECK(confidence BETWEEN 0 AND 1)  -- 关系可信度
);

-- 任务按版本推进。每个新任务绑定一份不可变的基线。
CREATE TABLE tasks (
  task_id TEXT PRIMARY KEY NOT NULL,  -- 任务标识
  index_id TEXT NOT NULL REFERENCES indexes_registry(index_id),  -- 索引标识
  issue TEXT NOT NULL,  -- 脱敏后的问题描述
  expected TEXT NOT NULL,  -- 预期行为
  status TEXT NOT NULL,  -- 当前处理状态
  version INTEGER NOT NULL DEFAULT 1,  -- 任务乐观锁版本
  created_at TEXT NOT NULL,  -- 创建时间（UTC）
  finished_at TEXT  -- 完成时间（UTC）
);

-- 每个任务最多修复三轮，保留各轮独立差异。
CREATE TABLE attempts (
  attempt_id TEXT PRIMARY KEY NOT NULL,  -- 修复轮次标识
  task_id TEXT NOT NULL REFERENCES tasks(task_id),  -- 任务标识
  seq INTEGER CHECK(seq BETWEEN 1 AND 3) NOT NULL,  -- 轮次序号（1 到 3）
  symbol_id TEXT NOT NULL REFERENCES symbols(symbol_id),  -- 符号标识
  patch_id TEXT,  -- 补丁制品标识
  status TEXT NOT NULL,  -- 当前处理状态
  impact TEXT,  -- 影响面说明
  rollback TEXT,  -- 恢复步骤
  UNIQUE(task_id, seq)
);

-- 基线运行的轮次和基线编号均为空，补丁运行同时具备两者。
CREATE TABLE runs (
  run_id TEXT PRIMARY KEY NOT NULL,  -- 测试执行编号
  index_id TEXT NOT NULL REFERENCES indexes_registry(index_id),  -- 索引标识
  attempt_id TEXT REFERENCES attempts(attempt_id),  -- 修复轮次标识
  baseline_id TEXT REFERENCES runs(run_id),  -- 冻结基线的执行编号
  profile TEXT NOT NULL,  -- 已登记的测试配置名
  status TEXT NOT NULL,  -- 当前处理状态
  elapsed_ms INTEGER,  -- 本次执行总耗时（毫秒）
  exit_code INTEGER  -- 测试进程退出码
);

-- 节点名称保留参数化后缀，同一次运行内不能重复。
CREATE TABLE test_nodes (
  run_id TEXT NOT NULL REFERENCES runs(run_id),  -- 测试执行编号
  node_id TEXT NOT NULL,  -- 完整 pytest 用例标识
  outcome TEXT NOT NULL,  -- 测试节点结论
  duration_ms INTEGER,  -- 节点耗时（毫秒）
  reason TEXT,  -- 原因说明
  PRIMARY KEY(run_id, node_id)
);

-- 记录任务操作轨迹，仅存脱敏内容。
CREATE TABLE events (
  event_id INTEGER PRIMARY KEY,  -- 事件流水号
  task_id TEXT NOT NULL REFERENCES tasks(task_id),  -- 任务标识
  kind TEXT NOT NULL,  -- 记录类型
  actor TEXT NOT NULL,  -- 操作者标识
  created_at TEXT NOT NULL,  -- 创建时间（UTC）
  payload TEXT NOT NULL  -- 脱敏后的事件数据
);

-- 同一目标下，同一补丁仅登记一次发布意向。
CREATE TABLE publications (
  publication_id TEXT PRIMARY KEY NOT NULL,  -- 发布意向标识
  attempt_id TEXT NOT NULL REFERENCES attempts(attempt_id),  -- 修复轮次标识
  target TEXT NOT NULL,  -- 授权仓库与目标分支
  patch_id TEXT NOT NULL,  -- 补丁制品标识
  status TEXT NOT NULL,  -- 当前处理状态
  remote_url TEXT,  -- 已确认的远端地址
  UNIQUE(target, patch_id)
);

-- 相同用户、操作和请求键复用已登记结果。
CREATE TABLE request_keys (
  actor TEXT NOT NULL,  -- 操作者标识
  action TEXT NOT NULL,  -- 操作与资源标识
  request_key TEXT NOT NULL,  -- 幂等请求键
  payload_hash TEXT NOT NULL,  -- 请求内容摘要
  result_ref TEXT NOT NULL,  -- 首次受理的结果标识
  PRIMARY KEY(actor, action, request_key)
);

-- 同一轮次最多只有一个排队或执行中的运行。
CREATE UNIQUE INDEX one_active_run ON runs(attempt_id)
  WHERE status IN ('queued','running') AND attempt_id IS NOT NULL;

-- 按调用目标回溯相关调用方。
CREATE INDEX reverse_calls ON refs(callee, line);

-- 按时间检索指定状态的任务。
CREATE INDEX pending_tasks ON tasks(status, created_at);

-- 增补字段：可修改的相对路径列表。
ALTER TABLE indexes_registry ADD COLUMN allowed_paths TEXT NOT NULL DEFAULT '[]';
-- 增补字段：脱敏报错栈。
ALTER TABLE tasks ADD COLUMN stack TEXT;
-- 增补字段：冻结基线的执行编号。
ALTER TABLE tasks ADD COLUMN baseline_id TEXT REFERENCES runs(run_id);
-- 增补字段：最近心跳时间（UTC）。
ALTER TABLE tasks ADD COLUMN heartbeat_at TEXT;

-- 每个任务保存至多三个不同的候选函数。
CREATE TABLE candidates (
  candidate_id TEXT PRIMARY KEY NOT NULL,  -- 候选位置标识
  task_id TEXT NOT NULL REFERENCES tasks(task_id),  -- 任务标识
  symbol_id TEXT NOT NULL REFERENCES symbols(symbol_id),  -- 符号标识
  rank INTEGER NOT NULL CHECK(rank BETWEEN 1 AND 3),  -- 候选排名
  reason TEXT NOT NULL,  -- 原因说明
  evidence TEXT NOT NULL CHECK(json_valid(evidence)),  -- 定位依据的 JSON 列表
  UNIQUE(task_id,rank), UNIQUE(task_id,symbol_id)
);
-- 增补字段：候选位置标识。
ALTER TABLE attempts ADD COLUMN candidate_id TEXT REFERENCES candidates(candidate_id);
-- 增补字段：校验结果。
ALTER TABLE attempts ADD COLUMN checks TEXT;

-- 制品文件保存在库外，读取时校对相对路径和摘要。
CREATE TABLE artifacts (
  artifact_id TEXT PRIMARY KEY NOT NULL,  -- 制品标识
  attempt_id TEXT NOT NULL REFERENCES attempts(attempt_id),  -- 修复轮次标识
  run_id TEXT REFERENCES runs(run_id),  -- 测试执行编号
  kind TEXT NOT NULL CHECK(kind IN ('diff','log','junit','report')),  -- 记录类型
  relative_path TEXT NOT NULL UNIQUE,  -- 相对路径
  sha256 TEXT NOT NULL CHECK(length(sha256)=64),  -- 文件内容摘要
  created_at TEXT NOT NULL  -- 创建时间（UTC）
);

-- 人工审批绑定实际运行、制品、目标和任务版本。
CREATE TABLE approvals (
  approval_id TEXT PRIMARY KEY NOT NULL,  -- 人工审批标识
  attempt_id TEXT NOT NULL REFERENCES attempts(attempt_id),  -- 修复轮次标识
  run_id TEXT NOT NULL REFERENCES runs(run_id),  -- 测试执行编号
  patch_id TEXT NOT NULL REFERENCES artifacts(artifact_id),  -- 补丁制品标识
  actor TEXT NOT NULL,  -- 操作者标识
  target TEXT NOT NULL,  -- 授权仓库与目标分支
  base_revision TEXT NOT NULL,  -- 审批对应的提交号
  approved_at TEXT NOT NULL,  -- 审批时间（UTC）
  task_version INTEGER NOT NULL CHECK(task_version>0),  -- 审批时绑定的任务版本
  UNIQUE(attempt_id,run_id,target,task_version)
);
-- 增补字段：人工审批标识。
ALTER TABLE publications ADD COLUMN approval_id TEXT REFERENCES approvals(approval_id);

-- 冻结评测清单，重新标注后生成新版本。
CREATE TABLE suites (
  suite_id TEXT PRIMARY KEY NOT NULL,  -- 评测集标识
  repo_id TEXT NOT NULL REFERENCES repositories(repo_id),  -- 仓库快照标识
  name TEXT NOT NULL,  -- 评测集名称
  created_at TEXT NOT NULL,  -- 创建时间（UTC）
  manifest_hash TEXT NOT NULL UNIQUE  -- 冻结清单摘要
);

-- 一份评测集中的每个任务只计入一次。
CREATE TABLE suite_cases (
  suite_id TEXT NOT NULL REFERENCES suites(suite_id),  -- 评测集标识
  case_id TEXT NOT NULL,  -- 评测用例编号
  task_id TEXT NOT NULL REFERENCES tasks(task_id),  -- 任务标识
  truth_ref TEXT NOT NULL,  -- 人工答案引用键
  source_type TEXT NOT NULL CHECK(source_type IN ('historical','seeded')),  -- 历史缺陷或人工植入
  PRIMARY KEY(suite_id,case_id), UNIQUE(suite_id,task_id)
);

-- 按结论汇总测试节点。
CREATE INDEX nodes_by_outcome ON test_nodes(run_id,outcome);

-- 按时间顺序查看任务事件。
CREATE INDEX event_history ON events(task_id,event_id);

-- 校验补丁运行引用的基线、测试配置和索引是否同时匹配。
CREATE TRIGGER check_run BEFORE INSERT ON runs
WHEN (NEW.attempt_id IS NULL) <> (NEW.baseline_id IS NULL)
 OR (NEW.baseline_id IS NOT NULL AND NOT EXISTS (
   SELECT 1 FROM runs b JOIN attempts a ON a.attempt_id=NEW.attempt_id
   JOIN tasks t ON t.task_id=a.task_id
   WHERE b.run_id=NEW.baseline_id AND b.attempt_id IS NULL
     AND b.profile=NEW.profile AND b.index_id=NEW.index_id
     AND t.index_id=b.index_id AND t.baseline_id=b.run_id))
BEGIN SELECT RAISE(ABORT,'BASELINE_MISMATCH'); END;

-- 新轮次只能引用本任务、本索引下的候选符号。
CREATE TRIGGER check_attempt BEFORE INSERT ON attempts
WHEN NOT EXISTS (
  SELECT 1 FROM candidates c JOIN tasks t ON t.task_id=c.task_id
  JOIN symbols s ON s.symbol_id=c.symbol_id
  WHERE c.candidate_id=NEW.candidate_id AND c.task_id=NEW.task_id
    AND c.symbol_id=NEW.symbol_id AND s.index_id=t.index_id)
BEGIN SELECT RAISE(ABORT,'STALE_TARGET'); END;

-- 发布前核对人工批准记录、测试状态、补丁和当前任务版本。
CREATE TRIGGER check_approval BEFORE INSERT ON publications
WHEN NOT EXISTS (
  SELECT 1 FROM approvals p JOIN runs r ON r.run_id=p.run_id
  JOIN attempts a ON a.attempt_id=r.attempt_id
  JOIN tasks t ON t.task_id=a.task_id
  WHERE p.approval_id=NEW.approval_id AND p.target=NEW.target
    AND p.attempt_id=NEW.attempt_id AND a.attempt_id=p.attempt_id
    AND p.patch_id=NEW.patch_id AND p.patch_id=a.patch_id
    AND p.task_version=t.version AND r.status='finished' AND r.exit_code=0)
BEGIN SELECT RAISE(ABORT,'REVIEW_REQUIRED'); END;
