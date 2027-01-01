---
name: measurement-sanity-check
description: 训练前测量契约审计：检查量纲/计数与 log1p 缩放提示、方差膨胀、NaN/Inf/异常负值、measured_mask 未测占位符，并计算 Null、Shuffled、Mean 与 Oracle 四项基线分。
metadata:
  origin: self-built
  version: "1.0.0"
  tags:
    - sanity-check
    - baselines
    - measurement-contract
    - masked-metrics
---

# 训练前测量契约与基线校验（measurement-sanity-check）

在正式训练或调参前验证目标矩阵与可选预测矩阵的量纲、异常值、掩码契约，并在有效观测项上给出四项锚点基线分。

## 何时用 / 何时不用

**适用：**
- 新数据或新预处理管线产出目标矩阵后，核查 raw counts vs `log1p` vs delta/z-score 量纲是否一致。
- 数据含缺失测量（`measured_mask=False`），需要防止未测占位零值混入指标或训练损失。
- 评估新模型前建立 `Null`、`Shuffled`、`Mean/Common-Response` 与 `Oracle` 四个参考锚点，确认评分器无符号翻转或尺度错误。

**不适用：**
- 跨划分实体/时间/血缘泄漏审计（改用 `leakage-and-split-auditor`）。
- 单细胞表达矩阵交互浏览（改用 `h5ad-web-explorer`）。
- 生成多数据集热图与消融瀑布图（改用 `eval-diagnostic-plots`）。

## 操作步骤

1. **准备目标矩阵与可选掩码/候选预测**
   - 支持 `.csv`/`.tsv`（首列为行 ID，纯标准库读取）以及 `.npy`/`.npz`（需 `numpy`，可指定 `--y-key`/`--mask-key`/`--pred-key`）。
   - 若任务为非负计数或非负强度，附加 `--disallow-negative` 将负值升为 `FAIL`。
2. **执行契约检查与锚点基线计算**
   - 传入 `--mask <MASK_FILE>` 时，统计与基线**严格限定在 `measured_mask=True` 的有限值上**，并单独统计未测位置中零值与 `NaN` 数量。
   - 若样本量偏小或需防均值基线自泄漏，附加 `--loo-mean` 使用留一特征均值作为 Common-Response 基线。
   - 门禁流水线中附加 `--fail-on-error` 与 `--json-out <SANITY_JSON>`。
3. **对照四项基线读数判定是否允许开训**
   - 确认 `oracle` 满足 `MAE=0, RMSE=0, r=1, rho=1`（验证指标方向与对齐无误）。
   - 检查候选模型（若传入 `--y-pred`）是否显著优于 `null_zero`、`shuffled` 与 `mean_common_response`；若未超过 `mean_common_response`，先排查模型坍缩到平均响应或量纲失配。
   - 若告警 `variance_inflation`（`p99/p01 > 1e4`）或 `constant_features`，核查离群点与零方差特征预处理。

## 输出格式与硬边界

- **输出产物**：标准输出报告及可选 JSON（含 `overall_status`、`mask_summary`、`scale_hint`、`distribution`、`feature_variance`、`baselines` 与 `issues`）。
- **硬边界**：
  - **严禁把 `measured_mask=False` 的占位 `0.0` 当作真实零效应**；发现未测零值会强制报 `WARN` 提示保留掩码。
  - `scale_hint` 仅基于数值分布特征启发式推断，不能替代数据字典中的显式物理/实验单位记录。
  - 有效观测内的 `NaN`/`Inf` 或候选预测中的非有限值默认视为 `FAIL`，不得静默填充后宣称通过。
  - 本检查仅验证测量契约与基础下上界锚点，不代表模型具备泛化能力或已通过外部/官方评估。

## 随附脚本

- `scripts/sanity_check.py`：CSV/TSV 与 `--demo` 纯标准库零依赖，`.npy`/`.npz` 自动启用 `numpy`。

```bash
# 1) 纯标准库合成演示（含未测零值、常量特征与离群点）
python scripts/sanity_check.py --demo --loo-mean

# 2) 审计目标矩阵 + 掩码 + 候选预测
python scripts/sanity_check.py \
  --y-true <DATA_DIR>/y_true.csv \
  --mask <DATA_DIR>/measured_mask.csv \
  --y-pred <OUT_DIR>/y_pred.csv \
  --loo-mean \
  --json-out <OUT_DIR>/sanity_report.json \
  --fail-on-error

# 3) 审计非负计数矩阵 .npz
python scripts/sanity_check.py \
  --y-true <DATA_DIR>/targets.npz --y-key counts \
  --mask <DATA_DIR>/targets.npz --mask-key measured_mask \
  --disallow-negative \
  --fail-on-error
```
