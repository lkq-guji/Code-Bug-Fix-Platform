/** 由 npm run api:sync 从后端模型生成。请在 Python 契约中修改字段。 */
export type paths = Record<string, never>;
export type webhooks = Record<string, never>;
export interface components {
    schemas: {
        /**
         * AnalysisQuery
         * @description 符号模式可列出全部定义，定位模式必须提供问题描述。
         */
        AnalysisQuery: {
            /**
             * Mode
             * @default symbols
             * @enum {string}
             */
            mode: "symbols" | "locate";
            /**
             * Query
             * @description 限定名、路径或问题描述
             * @default
             */
            query: string;
            /**
             * Expected
             * @description 可选的预期行为
             * @default
             */
            expected: string;
            /**
             * Stack
             * @description 只提取堆栈中的文件和行号，不存储原文
             * @default
             */
            stack: string;
            /**
             * Offset
             * @description 符号列表起点，页长为 30
             * @default 0
             */
            offset: number;
        };
        /**
         * AnalysisResult
         * @description 页面按实际使用的检索方式展示降级提示。
         */
        AnalysisResult: {
            /**
             * Route
             * @enum {string}
             */
            route: "symbols" | "bm25" | "hybrid";
            /** Total */
            total: number;
            /** Definitions */
            definitions: number;
            /** Calls */
            calls: number;
            /** Uncertain */
            uncertain: number;
            /** Failed */
            failed: string[];
            /** Results */
            results: components["schemas"]["Match"][];
        };
        /** AttemptDetail */
        AttemptDetail: {
            /**
             * Attempt Id
             * @description 轮次标识
             */
            attempt_id: string;
            /**
             * Status
             * @description 当前阶段
             * @enum {string}
             */
            status: "generating" | "validated" | "testing" | "passed" | "failed" | "rejected";
            /**
             * Local Applied
             * @default false
             */
            local_applied: boolean;
            /**
             * Patch Id
             * @description 补丁尚未生成时为空
             */
            patch_id: string | null;
            /**
             * Diff
             * @description 统一差异文本
             */
            diff: string | null;
            /**
             * Checks
             * @description 与内部校验器共享检查类型
             */
            checks: components["schemas"]["PatchCheck"][];
            /**
             * Impact
             * @description 影响的符号和路径
             */
            impact: string[] | null;
            /**
             * Rollback
             * @description 恢复步骤
             */
            rollback: string | null;
            /**
             * Runs
             * @description 对应的运行编号
             */
            runs: string[];
        };
        /**
         * AttemptReceipt
         * @description 单轮生成及验证状态。
         */
        AttemptReceipt: {
            /**
             * Attempt Id
             * @description 轮次标识
             */
            attempt_id: string;
            /**
             * Status
             * @description 当前阶段
             * @enum {string}
             */
            status: "generating" | "validated" | "testing" | "passed" | "failed" | "rejected";
        };
        /**
         * BaselineNode
         * @description 原始提交上一条 pytest 用例的执行结果。
         */
        BaselineNode: {
            /**
             * Node Id
             * @description 包含路径、类名及参数化后缀的完整节点名
             */
            node_id: string;
            /**
             * Outcome
             * @description 运行结果分类
             * @enum {string}
             */
            outcome: "passed" | "failed" | "error" | "skipped" | "missing";
            /**
             * Duration Ms
             * @description 未完成的耗时记为空
             */
            duration_ms?: number | null;
            /**
             * Reason
             * @description 脱敏后的失败或跳过原因
             * @default
             */
            reason: string;
        };
        /**
         * Call
         * @description 仅展示范围内的调用点，动态分派单独标记。
         */
        Call: {
            /** File Id */
            file_id: string;
            /** Path */
            path: string;
            /**
             * Name
             * @description 限定名
             */
            name: string;
            /**
             * Line
             * @description 实际跳转行号
             */
            line: number;
            /**
             * Column
             * @description 调用表达式在该行的 UTF-8 字节偏移，从 0 开始
             */
            column: number;
            /**
             * Uncertain
             * @description 仅为动态调用疑点，需人工核实
             */
            uncertain: boolean;
        };
        /**
         * CancelTask
         * @description API-14 请求取消活动任务。
         */
        CancelTask: {
            /**
             * Version
             * @description 预期任务版本
             */
            version: number;
            /**
             * Reason
             * @description 取消原因
             */
            reason: string;
        };
        /**
         * Candidate
         * @description 人工确认前展示的候选函数。
         */
        Candidate: {
            /**
             * Id
             * @description 确认时传入 candidate_id
             */
            id: string;
            /**
             * Path
             * @description 相对文件名
             */
            path: string;
            /**
             * Symbol
             * @description 限定名
             */
            symbol: string;
            /**
             * Line
             * @description 定义行
             */
            line: number;
            /**
             * Reason
             * @description 排序依据
             */
            reason: string;
            /**
             * Callers
             * @description 可能受影响的调用方
             */
            callers: string[];
        };
        /**
         * CaseResult
         * @description 逐例状态和脱敏证据，可在执行未完成时查询。
         */
        CaseResult: {
            /**
             * Task Id
             * @description 任务编号
             */
            task_id: string;
            /**
             * Status
             * @description 统计状态
             * @enum {string}
             */
            status: "pending" | "finished" | "failed" | "interrupted";
            /**
             * Revision
             * @description 仓库提交号
             */
            revision?: string | null;
            /**
             * Evidence
             * @description 脱敏证据引用
             */
            evidence?: string[];
        };
        /**
         * ConfirmTarget
         * @description API-05 首次确认与失败重试共用请求。
         */
        ConfirmTarget: {
            /**
             * Diff
             * @description 人工提供的统一差异，留空调用模型
             */
            diff?: string | null;
            /**
             * Candidate Id
             * @description 选定的候选
             */
            candidate_id: string;
            /**
             * Version
             * @description 防止提交过期选择
             */
            version: number;
            /**
             * Previous Attempt Id
             * @description 重试时的上一轮
             */
            previous_attempt_id?: string | null;
            /**
             * Reason
             * @description 重试原因
             */
            reason?: string | null;
        };
        /**
         * CreateIndex
         * @description API-02 限定单模块索引的可写范围和基线配置。
         */
        CreateIndex: {
            /**
             * Module
             * @description 模块相对目录
             */
            module: string;
            /**
             * Profile
             * @description 后端测试配置别名
             */
            profile: string;
        };
        /**
         * CreateSuite
         * @description 冻结同一仓库下的评测任务清单。
         */
        CreateSuite: {
            /**
             * Name
             * @description 评测集名称
             */
            name: string;
            /**
             * Repo Id
             * @description 共同仓库
             */
            repo_id: string;
            /**
             * Cases
             * @description 待冻结清单
             */
            cases: components["schemas"]["SuiteCase"][];
        };
        /**
         * CreateTask
         * @description API-03 提交问题描述和复现信息。
         */
        CreateTask: {
            /**
             * Index Id
             * @description 已就绪的索引
             */
            index_id: string;
            /**
             * Issue
             * @description 实际行为和复现步骤
             */
            issue: string;
            /**
             * Expected
             * @description 期望行为
             */
            expected: string;
            /**
             * Stack
             * @description 可选的脱敏报错栈
             */
            stack?: string | null;
        };
        /**
         * Credentials
         * @description 登录和首次建号共用的输入结构，避免口令出现在对象的日志表示中。
         */
        Credentials: {
            /**
             * Username
             * @description 本机用户名，使用字母、数字、下划线或短横线
             */
            username: string;
            /**
             * Password
             * Format: password
             * @description 本机口令，8 至 256 个字符
             */
            password: string;
        };
        /**
         * Definition
         * @description 限定名和定义行号共同区分嵌套定义及同名符号。
         */
        Definition: {
            /**
             * Kind
             * @description 符号类别
             * @enum {string}
             */
            kind: "class" | "function" | "method" | "import";
            /**
             * Name
             * @description 定义名或单条导入语句
             */
            name: string;
            /**
             * Qualified Name
             * @description 含父类及外层函数的限定名
             */
            qualified_name: string;
            /**
             * Line Start
             * @description 起始行，包含装饰器
             */
            line_start: number;
            /**
             * Line End
             * @description 结束行，含该行
             */
            line_end: number;
            /**
             * Definition Line
             * @description 实际定义所在行，用于点击跳转
             */
            definition_line: number;
        };
        /**
         * ErrorDetail
         * @description 前端按稳定的错误码分流，提示文字仅供展示。
         */
        ErrorDetail: {
            /**
             * Code
             * @description 机器可读的错误码
             */
            code: string;
            /**
             * Message
             * @description 脱敏后的中文提示
             */
            message: string;
            /**
             * Retryable
             * @description 是否适合稍后重试
             * @default false
             */
            retryable: boolean;
            /**
             * Field
             * @description 可选的校验失败字段
             */
            field?: string | null;
        };
        /**
         * Failure
         * @description 业务、参数校验和框架异常共用此结构。
         */
        Failure: {
            /**
             * Request Id
             * @description 用于追踪本次失败
             */
            request_id: string;
            /** @description 错误详情 */
            error: components["schemas"]["ErrorDetail"];
        };
        /**
         * FilePreview
         * @description 只读文件内容，不包含本机路径、模型推断或调用关系。
         */
        FilePreview: {
            /** @description 已验证的文件标识和访问范围 */
            file: components["schemas"]["SourceEntry"];
            /**
             * Content
             * @description 保留源文件换行的解码文本
             */
            content: string;
            /**
             * Encoding
             * @description 文件原编码
             */
            encoding: string;
            /**
             * Symbols
             * @description 单文件的类、函数和导入列表
             */
            symbols: components["schemas"]["Definition"][];
        };
        /**
         * HealthStatus
         * @description 仅展示应用与数据库的状态，隐藏本地文件位置。
         */
        HealthStatus: {
            /**
             * Status
             * @description 应用是否可用
             * @constant
             */
            status: "ok";
            /**
             * Version
             * @description 平台版本
             */
            version: string;
            /**
             * Database
             * @description SQLite 表结构是否符合预期
             * @constant
             */
            database: "ok";
            /**
             * Schema Version
             * @description PRAGMA user_version 版本
             */
            schema_version: number;
            /**
             * Table Count
             * @description 实际业务表数
             */
            table_count: number;
        };
        /** HistoryChange */
        HistoryChange: {
            /** Version */
            version: number;
            /** Deleted */
            deleted: boolean;
        };
        /**
         * IndexProgress
         * @description API-11 展示登记信息和真实阻塞原因。
         */
        IndexProgress: {
            /**
             * Index Id
             * @description 轮询使用的编号
             */
            index_id: string;
            /**
             * Scope Id
             * @description 冻结的可写范围
             */
            scope_id: string;
            /**
             * Status
             * @description 构建状态
             * @enum {string}
             */
            status: "queued" | "building" | "ready" | "failed";
            /**
             * Baseline Id
             * @description 基线运行标识
             */
            baseline_id: string | null;
            /**
             * Errors
             * @description 脱敏后的解析或环境异常
             */
            errors: string[];
            /**
             * File Count
             * @description 已处理文件数
             */
            file_count: number;
            /**
             * Repo Id
             * @description 当前快照编号
             */
            repo_id: string;
            /**
             * Module
             * @description 模块相对路径
             */
            module: string;
            /**
             * Profile
             * @description 授权测试配置
             */
            profile: string;
            /**
             * Nodes
             * @description 已冻结的逐项测试基线
             */
            nodes?: components["schemas"]["BaselineNode"][];
            /** Failure Hints */
            failure_hints?: {
                [key: string]: string[];
            };
            /** Auto Profile */
            auto_profile?: string | null;
            /**
             * Current Head
             * @description 测试失败且本地 HEAD 已变化时返回新提交
             */
            current_head?: string | null;
            /**
             * Test Problem
             * @description 运行前检查未通过的原因
             */
            test_problem?: string | null;
            /**
             * Blocker
             * @description 完整索引暂不可用的原因
             */
            blocker: string | null;
        };
        /**
         * IndexReceipt
         * @description 模块索引受理凭据。
         */
        IndexReceipt: {
            /**
             * Index Id
             * @description 轮询使用的编号
             */
            index_id: string;
            /**
             * Scope Id
             * @description 冻结的可写范围
             */
            scope_id: string;
            /**
             * Status
             * @description 构建状态
             * @enum {string}
             */
            status: "queued" | "building" | "ready" | "failed";
        };
        /** LocalEdit */
        LocalEdit: {
            /**
             * Action
             * @enum {string}
             */
            action: "apply" | "undo";
            /** Patch Id */
            patch_id: string;
            /** Run Id */
            run_id: string;
            /** Version */
            version: number;
        };
        /**
         * Match
         * @description 检索证据和调用位置均来自同一固定提交。
         */
        Match: {
            /** File Id */
            file_id: string;
            /** Path */
            path: string;
            /**
             * Name
             * @description 限定名
             */
            name: string;
            /**
             * Line
             * @description 实际跳转行号
             */
            line: number;
            /** Symbol Id */
            symbol_id: string;
            /** Start */
            start: number;
            /** End */
            end: number;
            /** Snippet */
            snippet: string;
            /**
             * Evidence Line
             * @description 证据片段起始行，独立于定义跳转位置
             */
            evidence_line: number;
            /**
             * Matched
             * @description 片段中出现的检索词
             */
            matched: string[];
            /** Lexical */
            lexical?: number | null;
            /** Semantic */
            semantic?: number | null;
            /** Score */
            score?: number | null;
            /**
             * Frame
             * @default false
             */
            frame: boolean;
            /** Callers */
            callers: components["schemas"]["Call"][];
            /** Callees */
            callees: components["schemas"]["Call"][];
        };
        /**
         * Metric
         * @description 按原始计数计算比例或平均耗时，避免 JSON 和 Markdown 各自计算。
         */
        Metric: {
            /**
             * Numerator
             * @description 分子，计数或累计耗时毫秒数
             */
            numerator: number;
            /**
             * Denominator
             * @description 分母，纳入统计的样本数
             */
            denominator: number;
            /**
             * Reason
             * @description 分母为零时必须解释原因
             */
            reason?: string | null;
            /**
             * Value
             * @description 未经舍入的商，分母为零时返回 null
             */
            readonly value: number | null;
        };
        /**
         * ModuleOption
         * @description 目录中的 Python 生产源码数量，允许以父目录作为模块。
         */
        ModuleOption: {
            /**
             * Path
             * @description 相对仓库根的目录
             */
            path: string;
            /**
             * Count
             * @description 包含下级目录在内的候选生产文件数
             */
            count: number;
        };
        /**
         * NodeComparison
         * @description 同一完整 pytest 节点在基线、补丁中的结果。
         */
        NodeComparison: {
            /**
             * Node Id
             * @description 含路径、类和参数化后缀
             */
            node_id: string;
            /**
             * Before
             * @description 基线状态
             * @enum {string}
             */
            before: "passed" | "failed" | "error" | "skipped" | "missing";
            /**
             * After
             * @description 本轮状态
             * @enum {string}
             */
            after: "passed" | "failed" | "error" | "skipped" | "missing";
            /**
             * Duration Ms
             * @description 未完成时为空
             */
            duration_ms: number | null;
            /**
             * Reason
             * @description 脱敏原因，无异常可为空串
             */
            reason: string;
        };
        /**
         * PatchCheck
         * @description 一项路径、范围、语法或差异检查，供 API-06 展示。
         */
        PatchCheck: {
            /**
             * Name
             * @description 检查名称
             */
            name: string;
            /**
             * Passed
             * @description 本项是否通过
             */
            passed: boolean;
            /**
             * Message
             * @description 已脱敏的说明或拒绝原因
             */
            message: string;
            /**
             * Path
             * @description 有明确文件时填写仓库相对路径
             */
            path?: string | null;
            /**
             * Line
             * @description 有明确位置时填写行号
             */
            line?: number | null;
        };
        /**
         * Preview
         * @description 预览可访问的文件及本次实际完成的解析统计。
         */
        Preview: {
            /** @description 冻结范围和完整索引状态 */
            scope: components["schemas"]["IndexProgress"];
            /** @description 绑定的原始提交 */
            snapshot: components["schemas"]["SnapshotRef"];
            /**
             * Files
             * @description 选定模块、只读测试和配置文件
             */
            files: components["schemas"]["SourceEntry"][];
            /**
             * Parsed
             * @description 解析成功的许可 Python 源码数
             */
            parsed: number;
            /**
             * Failed
             * @description 解析存在异常的许可 Python 源码数
             */
            failed: number;
            /**
             * Outside
             * @description 未纳入本次查看范围的其余条目数
             */
            outside: number;
        };
        /**
         * Publication
         * @description 远端结果未知时保留原发布编号，先核对再重试。
         */
        Publication: {
            /**
             * Publication Id
             * @description 本地发布记录
             */
            publication_id: string;
            /**
             * Status
             * @description 远端确认状态
             * @enum {string}
             */
            status: "pending" | "published" | "failed" | "unknown";
            /**
             * Remote Url
             * @description 成功后返回 PR 链接
             */
            remote_url?: string | null;
        };
        /**
         * PublishRequest
         * @description API-09 审批绑定到特定版本与运行结果。
         */
        PublishRequest: {
            /**
             * Patch Id
             * @description 已审查补丁
             */
            patch_id: string;
            /**
             * Target
             * @description 授权分支别名
             */
            target: string;
            /**
             * Confirmed
             * @description 必须显式确认
             * @constant
             */
            confirmed: true;
            /**
             * Run Id
             * @description 已核对的测试运行
             */
            run_id: string;
            /**
             * Version
             * @description 审批时的任务版本
             */
            version: number;
            /**
             * Base Revision
             * @description 远端基准提交
             */
            base_revision: string;
        };
        /**
         * RegisterRepository
         * @description API-01 根据本机目录别名登记一个提交。
         */
        RegisterRepository: {
            /**
             * Root Key
             * @description 已配置的授权根
             */
            root_key: string;
            /**
             * Relative Path
             * @description 根目录下的相对位置
             */
            relative_path: string;
            /**
             * Ref
             * @description 待解析分支、标签或提交号
             */
            ref: string;
        };
        /**
         * RepositoryView
         * @description API-01 登记后和重新打开快照时使用相同字段。
         */
        RepositoryView: {
            /**
             * Repo Id
             * @description 仓库快照编号
             */
            repo_id: string;
            /**
             * Revision
             * @description Git 完整提交号
             */
            revision: string;
            /**
             * Dirty
             * @description 登记时是否有未提交改动
             */
            dirty: boolean;
            /**
             * Root Key
             * @description 授权目录别名
             */
            root_key: string;
            /**
             * Relative Path
             * @description Git 仓库的相对位置
             */
            relative_path: string;
            /**
             * Initialized
             * @description 本次接入已自动创建本地首次提交
             * @default false
             */
            initialized: boolean;
            /**
             * Branch
             * @description 当前工作区分支，分离 HEAD 时为空
             */
            branch: string | null;
            /**
             * File Count
             * @description 提交树中的条目总数
             */
            file_count: number;
            /**
             * Test Count
             * @description 按 pytest 命名约定识别的测试文件数
             */
            test_count: number;
            /**
             * Test Dirs
             * @description 测试文件所在的目录
             */
            test_dirs: string[];
            /**
             * Test Entries
             * @description 在固定提交中找到的测试入口
             */
            test_entries: {
                [key: string]: string;
            };
            /**
             * Test Problems
             * @description 不能运行的测试配置及处理方法
             */
            test_problems: {
                [key: string]: string;
            };
            /**
             * Suggested Profile
             * @description 按仓库中已提交的测试入口建议
             */
            suggested_profile: string;
            /**
             * Modules
             * @description 可选模块和生产源码数
             */
            modules: components["schemas"]["ModuleOption"][];
        };
        /**
         * RunDetail
         * @description API-08 分母采用冻结清单，新增节点另列。
         */
        RunDetail: {
            /**
             * Run Id
             * @description 运行编号
             */
            run_id: string;
            /**
             * Status
             * @description 重复请求可返回已有状态
             * @enum {string}
             */
            status: "queued" | "running" | "finished" | "failed" | "timed_out" | "interrupted";
            /**
             * Passed
             * @description 基线清单中通过数量
             */
            passed: number;
            /**
             * Total
             * @description 基线节点总数
             */
            total: number;
            /**
             * Nodes
             * @description 运行中可返回部分已完成项
             */
            nodes: components["schemas"]["NodeComparison"][];
            /**
             * Added Nodes
             * @description 新增节点
             */
            added_nodes?: components["schemas"]["NodeComparison"][];
            /**
             * Diagnosis
             * @description 运行中断时的原因和建议操作
             */
            diagnosis?: string | null;
            /**
             * Blockers
             * @description 阻止提交的原因
             */
            blockers?: string[];
        };
        /**
         * RunReceipt
         * @description 受理后返回的轮询凭据。
         */
        RunReceipt: {
            /**
             * Run Id
             * @description 运行编号
             */
            run_id: string;
            /**
             * Status
             * @description 重复请求可返回已有状态
             * @enum {string}
             */
            status: "queued" | "running" | "finished" | "failed" | "timed_out" | "interrupted";
        };
        /**
         * RunRequest
         * @description API-07 以轮次路径参数和校验后的补丁启动隔离测试。
         */
        RunRequest: {
            /**
             * Patch Id
             * @description 已核验的差异制品
             */
            patch_id: string;
            /**
             * Profile
             * @description 服务端登记的配置别名
             */
            profile: string;
        };
        /**
         * Sample
         * @description 本机已存在示例仓库时提供真实的快捷入口。
         */
        Sample: {
            /**
             * Root Key
             * @description 示例根别名
             */
            root_key: string;
            /**
             * Relative Path
             * @description 示例的相对目录
             */
            relative_path: string;
            /**
             * Ref
             * @description 演示固定版本
             */
            ref: string;
            /**
             * Module
             * @description 推荐的核心模块
             */
            module: string;
            /**
             * Profile
             * @description 推荐的测试配置
             */
            profile: string;
        };
        /**
         * ScopeHandoff
         * @description 双人联调时核对同一提交与许可清单，复用执行器约定的快照结构。
         */
        ScopeHandoff: {
            /** @description 生成清单的本机快照，跨机器时以完整提交号核对版本 */
            snapshot: components["schemas"]["Snapshot"];
            /**
             * Module
             * @description 冻结的仓库相对模块目录
             */
            module: string;
            /**
             * Profile
             * @description 双方约定的测试配置名
             */
            profile: string;
            /**
             * Allowed Paths
             * @description 仅包含已授权的生产源码相对路径
             */
            allowed_paths: string[];
        };
        /**
         * ScopeRef
         * @description 打开旧范围时直接使用服务端标识，避免重新解析当前分支。
         */
        ScopeRef: {
            /**
             * Index Id
             * @description 轮询使用的编号
             */
            index_id: string;
            /**
             * Scope Id
             * @description 冻结的可写范围
             */
            scope_id: string;
            /**
             * Status
             * @description 构建状态
             * @enum {string}
             */
            status: "queued" | "building" | "ready" | "failed";
            /**
             * Repo Id
             * @description 所属仓库快照
             */
            repo_id: string;
            /**
             * Module
             * @description 冻结的模块相对路径
             */
            module: string;
            /**
             * Profile
             * @description 登记的测试配置名
             */
            profile: string;
        };
        /**
         * SessionInfo
         * @description 页面据此显示角色和授权根，写请求将防伪串放入请求头。
         */
        SessionInfo: {
            /**
             * Username
             * @description 本机用户名
             */
            username: string;
            /**
             * Role
             * @description 角色
             * @enum {string}
             */
            role: "maintainer" | "evaluator";
            /**
             * Roots
             * @description 可用的仓库根别名
             */
            roots: string[];
            /**
             * Csrf Token
             * @description 随本次登录生成的请求防伪串
             */
            csrf_token: string;
        };
        /**
         * SetupState
         * @description 仅说明是否需要建号和当前浏览器是否已登录，不公开账户清单。
         */
        SetupState: {
            /**
             * Needs Setup
             * @description 本机尚无账户配置
             */
            needs_setup: boolean;
            /**
             * Signed In
             * @description 当前 Cookie 对应的会话仍有效
             */
            signed_in: boolean;
        };
        /**
         * Snapshot
         * @description 一个索引对应一个提交及一份已冻结的修改许可清单。
         */
        Snapshot: {
            /**
             * Repo Id
             * @description 已登记的仓库快照编号
             */
            repo_id: string;
            /**
             * Revision
             * @description 完整提交号
             */
            revision: string;
            /**
             * Index Id
             * @description 代码索引编号
             */
            index_id: string;
            /**
             * Scope Id
             * @description 修改许可清单编号
             */
            scope_id: string;
        };
        /**
         * SnapshotRef
         * @description 列表只使用本机别名和相对路径，绝对路径不出后端。
         */
        SnapshotRef: {
            /**
             * Repo Id
             * @description 仓库快照编号
             */
            repo_id: string;
            /**
             * Revision
             * @description Git 完整提交号
             */
            revision: string;
            /**
             * Dirty
             * @description 登记时是否有未提交改动
             */
            dirty: boolean;
            /**
             * Root Key
             * @description 授权目录别名
             */
            root_key: string;
            /**
             * Relative Path
             * @description Git 仓库的相对位置
             */
            relative_path: string;
        };
        /**
         * SourceEntry
         * @description 文件标识由服务端按索引和相对路径生成，不允许客户端指定读取路径。
         */
        SourceEntry: {
            /**
             * File Id
             * @description 排除项没有可读取的标识
             */
            file_id: string | null;
            /**
             * Path
             * @description 快照相对路径
             */
            path: string;
            /**
             * Access
             * @description 许可源码、只读上下文或排除项
             * @enum {string}
             */
            access: "source" | "readonly" | "excluded";
            /**
             * Reason
             * @description 权限分类或排除原因
             */
            reason: string;
            /**
             * Size
             * @description Git 对象字节数
             */
            size: number;
            /**
             * Error
             * @description 解析错误及行号，文件内容仍可查看
             */
            error?: string | null;
        };
        /** Success[AnalysisResult] */
        Success_AnalysisResult_: {
            /**
             * Request Id
             * @description 同一编号也通过 X-Request-Id 返回。
             */
            request_id: string;
            /** @description 对应接口的业务内容 */
            data: components["schemas"]["AnalysisResult"];
        };
        /** Success[AttemptDetail] */
        Success_AttemptDetail_: {
            /**
             * Request Id
             * @description 同一编号也通过 X-Request-Id 返回。
             */
            request_id: string;
            /** @description 对应接口的业务内容 */
            data: components["schemas"]["AttemptDetail"];
        };
        /** Success[AttemptReceipt] */
        Success_AttemptReceipt_: {
            /**
             * Request Id
             * @description 同一编号也通过 X-Request-Id 返回。
             */
            request_id: string;
            /** @description 对应接口的业务内容 */
            data: components["schemas"]["AttemptReceipt"];
        };
        /** Success[FilePreview] */
        Success_FilePreview_: {
            /**
             * Request Id
             * @description 同一编号也通过 X-Request-Id 返回。
             */
            request_id: string;
            /** @description 对应接口的业务内容 */
            data: components["schemas"]["FilePreview"];
        };
        /** Success[HealthStatus] */
        Success_HealthStatus_: {
            /**
             * Request Id
             * @description 同一编号也通过 X-Request-Id 返回。
             */
            request_id: string;
            /** @description 对应接口的业务内容 */
            data: components["schemas"]["HealthStatus"];
        };
        /** Success[IndexProgress] */
        Success_IndexProgress_: {
            /**
             * Request Id
             * @description 同一编号也通过 X-Request-Id 返回。
             */
            request_id: string;
            /** @description 对应接口的业务内容 */
            data: components["schemas"]["IndexProgress"];
        };
        /** Success[IndexReceipt] */
        Success_IndexReceipt_: {
            /**
             * Request Id
             * @description 同一编号也通过 X-Request-Id 返回。
             */
            request_id: string;
            /** @description 对应接口的业务内容 */
            data: components["schemas"]["IndexReceipt"];
        };
        /** Success[Preview] */
        Success_Preview_: {
            /**
             * Request Id
             * @description 同一编号也通过 X-Request-Id 返回。
             */
            request_id: string;
            /** @description 对应接口的业务内容 */
            data: components["schemas"]["Preview"];
        };
        /** Success[Publication] */
        Success_Publication_: {
            /**
             * Request Id
             * @description 同一编号也通过 X-Request-Id 返回。
             */
            request_id: string;
            /** @description 对应接口的业务内容 */
            data: components["schemas"]["Publication"];
        };
        /** Success[RepositoryView] */
        Success_RepositoryView_: {
            /**
             * Request Id
             * @description 同一编号也通过 X-Request-Id 返回。
             */
            request_id: string;
            /** @description 对应接口的业务内容 */
            data: components["schemas"]["RepositoryView"];
        };
        /** Success[RunDetail] */
        Success_RunDetail_: {
            /**
             * Request Id
             * @description 同一编号也通过 X-Request-Id 返回。
             */
            request_id: string;
            /** @description 对应接口的业务内容 */
            data: components["schemas"]["RunDetail"];
        };
        /** Success[RunReceipt] */
        Success_RunReceipt_: {
            /**
             * Request Id
             * @description 同一编号也通过 X-Request-Id 返回。
             */
            request_id: string;
            /** @description 对应接口的业务内容 */
            data: components["schemas"]["RunReceipt"];
        };
        /** Success[ScopeHandoff] */
        Success_ScopeHandoff_: {
            /**
             * Request Id
             * @description 同一编号也通过 X-Request-Id 返回。
             */
            request_id: string;
            /** @description 对应接口的业务内容 */
            data: components["schemas"]["ScopeHandoff"];
        };
        /** Success[SessionInfo] */
        Success_SessionInfo_: {
            /**
             * Request Id
             * @description 同一编号也通过 X-Request-Id 返回。
             */
            request_id: string;
            /** @description 对应接口的业务内容 */
            data: components["schemas"]["SessionInfo"];
        };
        /** Success[SetupState] */
        Success_SetupState_: {
            /**
             * Request Id
             * @description 同一编号也通过 X-Request-Id 返回。
             */
            request_id: string;
            /** @description 对应接口的业务内容 */
            data: components["schemas"]["SetupState"];
        };
        /** Success[SuiteReceipt] */
        Success_SuiteReceipt_: {
            /**
             * Request Id
             * @description 同一编号也通过 X-Request-Id 返回。
             */
            request_id: string;
            /** @description 对应接口的业务内容 */
            data: components["schemas"]["SuiteReceipt"];
        };
        /** Success[SuiteReport] */
        Success_SuiteReport_: {
            /**
             * Request Id
             * @description 同一编号也通过 X-Request-Id 返回。
             */
            request_id: string;
            /** @description 对应接口的业务内容 */
            data: components["schemas"]["SuiteReport"];
        };
        /** Success[SymbolPage] */
        Success_SymbolPage_: {
            /**
             * Request Id
             * @description 同一编号也通过 X-Request-Id 返回。
             */
            request_id: string;
            /** @description 对应接口的业务内容 */
            data: components["schemas"]["SymbolPage"];
        };
        /** Success[TaskDetail] */
        Success_TaskDetail_: {
            /**
             * Request Id
             * @description 同一编号也通过 X-Request-Id 返回。
             */
            request_id: string;
            /** @description 对应接口的业务内容 */
            data: components["schemas"]["TaskDetail"];
        };
        /** Success[TaskPage] */
        Success_TaskPage_: {
            /**
             * Request Id
             * @description 同一编号也通过 X-Request-Id 返回。
             */
            request_id: string;
            /** @description 对应接口的业务内容 */
            data: components["schemas"]["TaskPage"];
        };
        /** Success[TaskReceipt] */
        Success_TaskReceipt_: {
            /**
             * Request Id
             * @description 同一编号也通过 X-Request-Id 返回。
             */
            request_id: string;
            /** @description 对应接口的业务内容 */
            data: components["schemas"]["TaskReceipt"];
        };
        /** Success[TaskVersion] */
        Success_TaskVersion_: {
            /**
             * Request Id
             * @description 同一编号也通过 X-Request-Id 返回。
             */
            request_id: string;
            /** @description 对应接口的业务内容 */
            data: components["schemas"]["TaskVersion"];
        };
        /** Success[Workspace] */
        Success_Workspace_: {
            /**
             * Request Id
             * @description 同一编号也通过 X-Request-Id 返回。
             */
            request_id: string;
            /** @description 对应接口的业务内容 */
            data: components["schemas"]["Workspace"];
        };
        /** Success[bool] */
        Success_bool_: {
            /**
             * Request Id
             * @description 同一编号也通过 X-Request-Id 返回。
             */
            request_id: string;
            /**
             * Data
             * @description 对应接口的业务内容
             */
            data: boolean;
        };
        /** Success[dict] */
        Success_dict_: {
            /**
             * Request Id
             * @description 同一编号也通过 X-Request-Id 返回。
             */
            request_id: string;
            /**
             * Data
             * @description 对应接口的业务内容
             */
            data: {
                [key: string]: unknown;
            };
        };
        /** Success[dict[str, str]] */
        Success_dict_str__str__: {
            /**
             * Request Id
             * @description 同一编号也通过 X-Request-Id 返回。
             */
            request_id: string;
            /**
             * Data
             * @description 对应接口的业务内容
             */
            data: {
                [key: string]: string;
            };
        };
        /** Success[str] */
        Success_str_: {
            /**
             * Request Id
             * @description 同一编号也通过 X-Request-Id 返回。
             */
            request_id: string;
            /**
             * Data
             * @description 对应接口的业务内容
             */
            data: string;
        };
        /**
         * SuiteCase
         * @description API-15 只登记答案引用，模型不可访问参考内容。
         */
        SuiteCase: {
            /**
             * Case Id
             * @description 套件内唯一
             */
            case_id: string;
            /**
             * Task Id
             * @description 任务编号
             */
            task_id: string;
            /**
             * Truth Ref
             * @description 标注清单键
             */
            truth_ref: string;
            /**
             * Source Type
             * @description 历史或人工植入
             * @enum {string}
             */
            source_type: "historical" | "seeded";
        };
        /**
         * SuiteReceipt
         * @description 套件登记成功后生成的快照标识。
         */
        SuiteReceipt: {
            /**
             * Suite Id
             * @description 报告接口使用的套件号
             */
            suite_id: string;
            /**
             * Case Count
             * @description 登记用例数量
             */
            case_count: number;
            /**
             * Manifest Hash
             * @description 冻结清单摘要
             */
            manifest_hash: string;
        };
        /**
         * SuiteReport
         * @description API-10 报告包含逐例状态、原始计数与不可计算的原因。
         */
        SuiteReport: {
            /**
             * Suite Id
             * @description 冻结套件
             */
            suite_id: string;
            /**
             * Total Cases
             * @description 用例总数
             */
            total_cases: number;
            /**
             * Completed
             * @description 已完成用例数
             */
            completed: number;
            /**
             * Cases
             * @description 逐例结果
             */
            cases: components["schemas"]["CaseResult"][];
            /**
             * Passed
             * @description 通过节点总数
             */
            passed: number;
            /**
             * Total
             * @description 冻结节点总数
             */
            total: number;
            /**
             * Exceptions
             * @description 异常、缺失与零分母说明
             */
            exceptions: string[];
            /**
             * Metrics
             * @description 按指标名记录计算依据及结果
             */
            metrics?: {
                [key: string]: components["schemas"]["Metric"];
            };
        };
        /**
         * SymbolDetail
         * @description API-12 使用与校验器一致的目标符号，附带调用方限定名。
         */
        SymbolDetail: {
            /**
             * Symbol Id
             * @description 当前索引内的符号编号
             */
            symbol_id: string;
            /**
             * Path
             * @description 仓库相对路径，实际访问前由校验器复核
             */
            path: string;
            /**
             * Qualified Name
             * @description 包含模块、类等上下文的限定名
             */
            qualified_name: string;
            /**
             * Line Start
             * @description 定义起始行
             */
            line_start: number;
            /**
             * Line End
             * @description 定义结束行
             */
            line_end: number;
            /**
             * Callers
             * @description 直接调用方
             */
            callers: string[];
        };
        /**
         * SymbolPage
         * @description 按索引分页的符号列表。
         */
        SymbolPage: {
            /**
             * Items
             * @description 本页符号
             */
            items: components["schemas"]["SymbolDetail"][];
            /**
             * Next Cursor
             * @description 末页为空
             */
            next_cursor: string | null;
        };
        /**
         * TaskDetail
         * @description API-04 刷新时恢复候选、轮次及提交信息。
         */
        TaskDetail: {
            /**
             * Task Id
             * @description 任务编号
             */
            task_id: string;
            /**
             * Status
             * @description 主流程状态
             * @enum {string}
             */
            status: "locating" | "awaiting_target" | "generating" | "validated" | "testing" | "review" | "published" | "failed" | "rejected" | "cancelling" | "cancelled" | "interrupted";
            /**
             * Version
             * @description 单调递增的任务版本
             */
            version: number;
            /** Issue */
            issue: string;
            /** Expected */
            expected: string;
            /** Index Id */
            index_id: string;
            /**
             * Created At
             * Format: date-time
             * @description UTC 创建时间
             */
            created_at: string;
            /** Suites */
            suites: string[];
            /**
             * Candidates
             * @description 排名前三的函数
             */
            candidates: components["schemas"]["Candidate"][];
            /**
             * Attempts
             * @description 历史轮次
             */
            attempts: components["schemas"]["AttemptReceipt"][];
            /**
             * Events
             * @description 已脱敏的事件摘要
             */
            events: string[];
            /** @description 尚未提交时为空 */
            publication: components["schemas"]["Publication"] | null;
        };
        /**
         * TaskPage
         * @description 任务历史查询结果。
         */
        TaskPage: {
            /**
             * Items
             * @description 按时间与主键倒序
             */
            items: components["schemas"]["TaskSummary"][];
            /**
             * Next Cursor
             * @description 末页为空
             */
            next_cursor: string | null;
        };
        /**
         * TaskReceipt
         * @description 任务编号和当前状态。
         */
        TaskReceipt: {
            /**
             * Task Id
             * @description 任务编号
             */
            task_id: string;
            /**
             * Status
             * @description 主流程状态
             * @enum {string}
             */
            status: "locating" | "awaiting_target" | "generating" | "validated" | "testing" | "review" | "published" | "failed" | "rejected" | "cancelling" | "cancelled" | "interrupted";
        };
        /**
         * TaskSummary
         * @description API-13 列表项。
         */
        TaskSummary: {
            /**
             * Task Id
             * @description 任务编号
             */
            task_id: string;
            /**
             * Status
             * @description 主流程状态
             * @enum {string}
             */
            status: "locating" | "awaiting_target" | "generating" | "validated" | "testing" | "review" | "published" | "failed" | "rejected" | "cancelling" | "cancelled" | "interrupted";
            /**
             * Version
             * @description 单调递增的任务版本
             */
            version: number;
            /** Issue */
            issue: string;
            /** Expected */
            expected: string;
            /** Index Id */
            index_id: string;
            /**
             * Created At
             * Format: date-time
             * @description UTC 创建时间
             */
            created_at: string;
        };
        /**
         * TaskVersion
         * @description 写入时必须核对客户端看到的版本。
         */
        TaskVersion: {
            /**
             * Task Id
             * @description 任务编号
             */
            task_id: string;
            /**
             * Status
             * @description 主流程状态
             * @enum {string}
             */
            status: "locating" | "awaiting_target" | "generating" | "validated" | "testing" | "review" | "published" | "failed" | "rejected" | "cancelling" | "cancelled" | "interrupted";
            /**
             * Version
             * @description 单调递增的任务版本
             */
            version: number;
        };
        /**
         * Workspace
         * @description 用户可见的工作区，仅返回已授权的记录。
         */
        Workspace: {
            /** Plain Folders */
            plain_folders?: {
                [key: string]: string[];
            };
            /** Local Repos */
            local_repos?: {
                [key: string]: string[];
            };
            /**
             * Profiles
             * @description 测试配置名与中文说明
             */
            profiles: {
                [key: string]: string;
            };
            /**
             * Repositories
             * @description 按登记顺序倒排的快照
             */
            repositories: components["schemas"]["SnapshotRef"][];
            /**
             * Scopes
             * @description 可再次打开的模块
             */
            scopes: components["schemas"]["ScopeRef"][];
            /** @description 可用的 TiTiler 样本，未准备时为空 */
            sample: components["schemas"]["Sample"] | null;
        };
    };
    responses: never;
    parameters: never;
    requestBodies: never;
    headers: never;
    pathItems: never;
}
export type $defs = Record<string, never>;
export type operations = Record<string, never>;
