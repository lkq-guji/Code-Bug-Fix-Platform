/** 由 npm run api:sync 从后端模型生成。请在 Python 契约中修改字段。 */
export type paths = Record<string, never>;
export type webhooks = Record<string, never>;
export interface components {
    schemas: {
        /**
         * AttemptDetail
         * @description API-06 以同一轮次关联差异、检查和测试记录。
         */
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
        /**
         * IndexDetail
         * @description API-11 索引详情，基线仅在就绪后可用。
         */
        IndexDetail: {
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
         * Repository
         * @description 工作区状态只作提示，所有操作绑定固定提交。
         */
        Repository: {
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
        /** Success[IndexDetail] */
        Success_IndexDetail_: {
            /**
             * Request Id
             * @description 同一编号也通过 X-Request-Id 返回。
             */
            request_id: string;
            /** @description 对应接口的业务内容 */
            data: components["schemas"]["IndexDetail"];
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
        /** Success[Repository] */
        Success_Repository_: {
            /**
             * Request Id
             * @description 同一编号也通过 X-Request-Id 返回。
             */
            request_id: string;
            /** @description 对应接口的业务内容 */
            data: components["schemas"]["Repository"];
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
            /**
             * Created At
             * Format: date-time
             * @description UTC 创建时间
             */
            created_at: string;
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
    };
    responses: never;
    parameters: never;
    requestBodies: never;
    headers: never;
    pathItems: never;
}
export type $defs = Record<string, never>;
export type operations = Record<string, never>;
