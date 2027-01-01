---
name: eval-diagnostic-plots
description: 纯 Python 标准库生成三类评估诊断 SVG 图与单文件离线 HTML 报告包：本地与官方排名相关性及 top-k 倒挂散点、多数据集×多指标差值热图、父子消融瀑布图。
metadata:
  origin: self-built
  version: "1.0.0"
  tags:
    - diagnostics
    - svg
    - evaluation
    - visualization
---

# 评估诊断图生成工具（eval-diagnostic-plots）

无需 matplotlib/seaborn/pandas 等重型依赖，直接用 Python 标准库生成矢量 SVG 与带悬停提示的离线 HTML 诊断包。

## 何时用 / 何时不用

**适用：**
- 本地代理评估与官方/留出评估排序出现偏差，需要量化 Spearman ρ、Pearson r 与 `top-k` 倒挂对。
- 候选相对基线在多个数据集、多个指标（含升降方向混合及缺失 `N/A` 项）上需要一眼看清改善与回退分布。
- 需要展示父版本到子版本逐步改动（消融）的正负贡献与净增量瀑布图。

**不适用：**
- 汇总 Markdown/JSON 任务进展与引用关系看板（改用 `project-board-generator`）。
- 单细胞矩阵分布与 2D 嵌入散点探索（改用 `h5ad-web-explorer`）。
- 训练前数据量纲、掩码与 Null/Mean/Oracle 基线检查（改用 `measurement-sanity-check`）。

## 操作步骤

1. **整理输入 JSON（三个区块按需提供至少其一）**
   - `rank_comparison`：`[{"id": "M01", "local_score": 0.61, "official_score": 0.59}, ...]`；可选顶层 `top_k` 与 `higher_is_better`。
   - `delta_matrix`：`{"datasets": [...], "metrics": [...], "values": [[...]], "higher_is_better": [true, false, ...]}`；缺失单元格填 `null`。
   - `ablation`：`{"base_label": "Parent", "base_value": 0.61, "steps": [{"label": "+change", "delta": 0.02}], "final_label": "Child", "higher_is_better": true}`。
2. **运行脚本生成 SVG 与离线 HTML**
   - 脚本自动按存在的数据块输出对应 SVG 文件（`rank_correlation.svg`、`delta_heatmap.svg`、`ablation_waterfall.svg`）及整合页 `diagnostics.html`。
   - 可用 `--top-k` 覆盖默认 `top_k=3`，用 `--title` 覆盖报告标题。
3. **解读关键诊断信号**
   - **排名倒挂图**：红色节点表示仅出现在单侧 `top-k` 的错配候选；红色虚线连接在本地与官方间发生名次翻转的倒挂对。
   - **差值热图**：已按列对齐优劣方向（暖色=变好，冷色=变差）并按列对称归一化色阶；斜线 `N/A` 格子表示该数据集未覆盖此指标。
   - **消融瀑布图**：区分总计柱与增量柱，直接核验各步 `delta` 之和是否与 `final_value - base_value` 严格一致。

## 输出格式与硬边界

- **输出产物**（写入 `--out-dir`）：
  - `rank_correlation.svg`（若含 `rank_comparison`）
  - `delta_heatmap.svg`（若含 `delta_matrix`）
  - `ablation_waterfall.svg`（若含 `ablation`）
  - `diagnostics.html`（单文件内嵌上述 SVG、悬停提示与 JSON 摘要统计）
- **硬边界**：
  - 零重型第三方依赖，零 CDN 外链，可直接通过浏览器离线查看或把 SVG 插入报告/论文草稿。
  - 热图按列独立对称归一化，跨列比较绝对幅度时必须阅读格内标注的原始 `Δ` 数值。
  - `null` 缺失项绘制为斜线 `N/A`，严禁填 `0` 混作无变化。
  - 输入 JSON 若不包含三个有效区块之一，脚本以退出码 `2` 报错，不输出空图。

## 随附脚本

- `scripts/plot_diagnostics.py`：纯标准库实现，支持 `--demo` 自检。

```bash
# 1) 生成三图演示包（含 top-k 倒挂、混合方向热图与 N/A 格、消融瀑布）
python scripts/plot_diagnostics.py --demo --out-dir <OUT_DIR>/demo_diag

# 2) 使用自定义评估 JSON 生成诊断图包
python scripts/plot_diagnostics.py \
  --input <DATA_DIR>/eval_diagnostics.json \
  --out-dir <OUT_DIR>/eval_diag \
  --top-k 5 \
  --title "Round Diagnostics"
```
