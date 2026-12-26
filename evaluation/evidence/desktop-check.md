# TiTiler 桌面工作台复测

[逐项结果](desktop-check.json) · [草稿 PR](https://github.com/lkq-guji/titiler/pull/1)

Windows、Python 3.11，课程仓库提交 `507a96cec8ae16be42a1dacdc77400736ca54299`，较上游增加了半透明回归用例。分析范围为 `src/titiler/core/titiler/core`。补丁只改 utils.py 中的 render_image。

## 符号引用

[标注与计算方法](../../backend/app/runner/reference_score.py) 按文件和调用行核对目标文件、定义行、限定名和类型。每个样本只能返回一个目标。旧索引在 8 行同时将请求头的 get 方法误连到 Algorithms.get，得到 24/32。修正接收者推断后，27 个直接调用和 5 个可替换回调的默认绑定共 32/32。回调仍标为待复核。这是用于排错的固定样本回归成绩。

## 测试与恢复

- 桌面浏览器在独立数据库中通过本地 E5 和 BM25 混合检索定位目标，用 [人工差异](success.diff) 走校验与隔离执行。渲染测试 2/2，影响与回滚记录 1/1。另测越界拒绝和未修复失败路径。
- 两个独立副本分别使用原提交与 [已有模型补丁](deepseek/model.diff)，均执行 `python -m pytest -q -o pythonpath=src/titiler/core src/titiler/core/tests`。使用 tile-env 和临时补充的 OpenTelemetry SDK、pytest-asyncio 依赖。
- 89 项逐项对齐，通过数从 84 增至 85。分母包含 2 项预期失败，85/89 为 95.51%。仅 test_auto_partial_alpha 从失败变为通过。test_TilerFactory 的直方图长度和 test_tracing_enabled_success_path 的跟踪数量在两侧均与断言不符。
- 本地撤销可丢弃隔离副本。合并后在恢复分支撤销实际合入的修复提交，核对 utils.py 并重跑相同测试。受影响的瓦片和预览调用入口见 PR 说明。
