---
name: evaluator-noise-calibrator
description: Measure multi-seed parent_noise floor (std/range/quantiles) and replay baselines plus external receipts to evaluate failure screening, top-k close-leader pairwise accuracy/Spearman rho, and upgrade delta MAE vs zero-change forecast, emitting an A/B/C/D trust grade.
metadata:
  origin: self-built
  version: "1.0"
  tags:
    - evaluation
    - noise-floor
    - proxy-calibration
---

# 评估器噪声尺与可信度校准

先用父本多种子重复运行估计生成噪声底限，再按“粗筛故障、近邻排序、增益预测”三项独立能力回放外部权威回执，给出 `A/B/C/D` 信任等级。

## 何时用 / 何时不用

- **适用**：
  - 本地代理评估器将要用于模型筛选、终选排序或收益预估前。
  - 判断某个候选的分数涨幅是否显著超过父本随机波动（`d` 对比 `σ`）。
  - 检查“全局相关很高、但头部候选乱序”的假繁荣评估器。
- **不适用**：
  - 排查具体哪些样本贡献了增益或退化（改用 `paired-slice-decomposer`）。
  - 复算已发布榜单快照的官方名次（改用 `leaderboard-score-reconciler`）。

## 操作步骤

1. **建立 `parent_noise` 噪声尺**：在固定父本上对每个考场/折运行多种子（建议 `>= 5`），计算均值、样本标准差 `σ`（`ddof=1`）、极差与分位数。若某折 `σ == 0`，必须标记 `can_compute_zscore: false`，严禁硬算 `d/σ`。
2. **分项回放三项独立能力**：准备包含 `local_score`、`external_score`、`category`（`broken`/`baseline`/`candidate`）与可选 `pairs` 的校准 JSON，分别计算：
   - **(a) 粗筛故障 (`screening`)**：坏样本召回率、分离间隔与 Mann-Whitney AUROC。
   - **(b) 近邻排序 (`ordering`)**：全局 Spearman `rho`，以及按外部得分取前 `k`（或间距不超过 `close_margin`）后的成对排序准确率与 top-k Spearman `rho`。
   - **(c) 增益预测 (`gain_estimation`)**：对齐好方向后比较模型预测差值 `|local_delta - external_delta|` 的 MAE 与零变化基线 `|0 - external_delta|` 的 MAE（`skill_vs_zero = 1 - mae_model / mae_zero`）。
3. **判定信任等级**：
   - `A`：三项能力均达标（粗筛可靠 + 近邻排序强 + 增益 MAE 优于零变化预测）。
   - `B`：粗筛与近邻排序可靠，但增益幅度 MAE 不优于零变化（只用于排序，不用于点值预估）。
   - `C`：仅适合粗筛故障或方向粗看，不可用于近邻候选排序。
   - `D`：证据不足或校准失败（区分 `D_insufficient` 与 `D_failed`）。
4. **候选相对噪声尺核对**：对已校准评估器，使用 `check-candidate` 按主考场折与护栏折规则判定 `adopt_recommended` / `reject_recommended` / `inconclusive`；弱折或 `σ == 0` 折自动排除出 `zscore` 判决。

## 输出格式与硬边界

- 输出 JSON：`parent_noise`（逐折与汇总）、`capabilities`（`screening`/`ordering`/`gain_estimation`）、`trust_grade`（`A`/`B`/`C`/`D`）、`grade_reason`、`recommended_use`、`limitations`。
- **硬边界**：
  - 一种能力的证据不能替代另一种能力；全局 Spearman 高绝不自动证明 top-k 排序可靠。
  - `σ` 只是生成/评估随机波动，不是泛化误差或外部榜单不确定度。
  - 缺少破损样本或外部回执时必须标记 `insufficient_evidence`，不得虚报 `A/B`。
  - 未经实测校准前，本地分数只能标为本地分数，严禁线性换算或宣称等同于官方分。

## 随附脚本

```bash
# 运行内置自检（对比 A / C / D 三类评估器与 σ=0 保护）
python -X utf8 -B scripts/calibrate_trust.py --demo

# 基于校准输入 JSON 生成噪声尺与 A/B/C/D 信任报告
python -X utf8 -B scripts/calibrate_trust.py calibrate \
  --input <WORK_DIR>/calibration_input.json \
  --top-k 5 --direction higher \
  --out <WORK_DIR>/trust_report.json

# 用已固化的 parent_noise.json 判定候选多折配对差值（含护栏折）
python -X utf8 -B scripts/calibrate_trust.py check-candidate \
  --noise <WORK_DIR>/trust_report.json \
  --deltas <WORK_DIR>/candidate_deltas.json \
  --primary-folds F1,F2 --guard-folds F3 \
  --warn-sigma 2.0 --reject-sigma 2.0 --guard-sigma 3.0
```
