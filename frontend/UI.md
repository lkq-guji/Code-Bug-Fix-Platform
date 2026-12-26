# 前端界面规范

## 桌面工作台

首页以浅色背景和蓝色主操作呈现「试用示例」和「我的仓库」。历史记录从右上角打开。定位结果可跳转源码或带着问题进入修复任务。由本机服务管理单人会话。

## 基础样式

从 `src/style.css` 的 `:root` 引用全局变量。页面样式只处理各自的布局，通用控件的交互态统一维护。

| 用途 | 变量 | 使用规则 |
| --- | --- | --- |
| 背景 | `--canvas`、`--surface`、`--raised` | 依次用于工作区、侧栏和浮层。相邻内容优先用细分隔线区分 |
| 文字 | `--text`、`--secondary`、`--muted` | 对应主要内容、说明和元数据。正文用 `--sans`，源码、路径、提交号用 `--mono` |
| 强调 | `--accent`、`--on-accent`、`--selected` | 蓝色用于主要操作和当前选项，选中行配合文字、标记或边线 |
| 异常 | `--warning`、`--danger` | 明确问题与下一步，保留服务返回的请求标识，避免泄露口令 |
| 尺寸 | `--s1` 至 `--s6`、`--control`、`--radius` | 间距以 4px 为单位，常规控件高 36px，圆角 10px |

## 新页面接入

- 顶部工具通过 #tools 挂载。角色、可执行操作和服务状态取自现有业务逻辑，保留权限检查。
- 每个操作区只突出一个主操作。使用 UiButton 的 primary、secondary、ghost 区分层级。提交按钮显式设置 type="submit"，请求期间传入 busy。纯图标按钮同时提供 aria-label 和 title。
- 使用 FilterField 筛选、CopyButton 复制完整原文、UiNotice 显示反馈。筛选无结果与尚无数据应区分。所有输入框关联标签，保留键盘焦点轮廓。
- 浏览型页面使用列表与详情分栏。用 PaneDivider 调整宽度，收起侧栏时保留选择。长路径优先按目录断行，代码横向滚动限制在编辑器内。
- 源码工作台保持只读。Ctrl 或 Cmd 加 P 筛选文件，加 G 定位行号。工具栏提供换行、复制与侧栏切换，键盘操作也保留可点击入口。

## 本地验收

在 frontend 目录执行。浏览器用例依赖项目后端环境、Edge 和同级 target-repos 下的 TiTiler 样例仓库。使用独立测试服务和临时数据库。

```powershell
npm.cmd run api:check
npm.cmd run build
$env:UI_SCREENSHOTS = '../artifacts/graphite-ui'
npm.cmd run test:browser
```

检查电脑端截图，确认当前目录可见、源码行定位正确、分析结果可读、页面无横向溢出。
