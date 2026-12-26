# TiTiler 真实模型与草稿 PR 验收

本轮用独立 SQLite、真实 DeepSeek 服务和 GitHub 课程仓库，经过平台 FastAPI 路由完成。调用入口为本机 TestClient，使用临时维护者会话。之前的页面演示和三项人工差异对照独立保留。未合并、未修改默认分支，未向上游创建 PR。

## 可复查的结果

| 环节 | 实测 |
| --- | --- |
| 基准 | [acceptance-base](https://github.com/lkq-guji/titiler/tree/acceptance-base) 指向 507a96cec8ae16be42a1dacdc77400736ca54299，较上游 26a4b45 仅新增 test_auto_partial_alpha |
| 本地定位 | utils.py 第 59 行 render_image 首位命中。模型输入包含问题、预期、失败节点名、目标限定名和该函数源码，未传整库、测试正文或标注 |
| API-05、06 | deepseek-flash 一次生成，未重试。生成及校验请求约 22.06 秒，11 项检查通过。[生成记录](../evaluation/evidence/deepseek/generation.json) · [统一差异](../evaluation/evidence/deepseek/model.diff) |
| API-07、08 | [节点对照](../evaluation/evidence/deepseek/tests.json) 显示上游用例保持通过，半透明用例从失败转通过，2/2，无阻断项。独立工作树，测试配置 titiler_rendering |
| API-15、10 | [原始报告](../evaluation/evidence/deepseek/report.md) · [JSON](../evaluation/evidence/deepseek/report.json)。建任务到测试完成 37.064 秒，不含建基线和远端发布。影响与回滚 1/1，独立定位标注指标仍为空 |
| API-09 | 在用户明确授权下核对单函数差异、运行编号和目标，提交 confirmed=true，平台返回 published，含义是草稿已建。[审批与摘要](../evaluation/evidence/deepseek/approval.json) · [任务事件](../evaluation/evidence/deepseek/publication.json) |
| GitHub 回读 | [草稿 PR #1](https://github.com/lkq-guji/titiler/pull/1) 从 repair/92561f2dacf84e629913830f8cb6be9b 指向 acceptance-base。[修复提交](https://github.com/lkq-guji/titiler/commit/7230a79171fd24f58d999850995167cf1d7bf458) 仅改 utils.py，增加 7 行、删除 1 行。按提交读取远端原始文件，SHA-256 与隔离应用补丁后的文件一致 |

## 答辩核查

打开 PR 的 Files changed，查看自动格式判断。原先所有像素的 alpha 均非零时即选 JPEG，50 也会被视为完全不透明。现对整数掩膜逐像素比较类型上限。布尔和其他掩膜沿用原先逻辑，显式指定格式不变。浮点 alpha 的自动选择及所有调用端点仍需另外验证。仅本次整数颜色映射场景实测通过，不据此推断全仓库正确率。

复测可按 [验收与答辩](验收与答辩.md) 准备环境，使用本轮 model.diff 走人工差异路径，避免再次计费或发布。复现真实生成需单独配置模型并授权传输，模型输出可能变化。远端令牌仅在本次验收进程中使用，未写入项目配置或交付包。请勿重复创建 PR。
