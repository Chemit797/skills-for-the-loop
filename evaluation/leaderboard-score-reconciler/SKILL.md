---
name: leaderboard-score-reconciler
description: Deterministically recompute leaderboard positions, exact unrounded score diffs, tie-aware competition ranks, and weighted multi-task aggregations from raw JSON/CSV snapshots while separating observed fields from computed ranks and recording SHA-256 provenance.
metadata:
  origin: self-built
  version: "1.0"
  tags:
    - evaluation
    - leaderboard
    - provenance
---

# 榜单快照确定性复算与对账

从保存的原始 JSON/CSV 榜单快照确定性复算精确未舍入差值、并列竞赛排名与多任务加权汇总，严格区分“原始观测字段”和“本地计算名次”并固化输入 SHA-256。

## 何时用 / 何时不用

- **适用**：
  - 核对外部榜单或异步回执导出文件，确认目标提交的真实未舍入差距、并列数与排名。
  - 将多个子任务/多榜得分按既定权重汇总，同时检查展示位数舍入是否与原始值一致。
  - 对比两份不同时间点的快照，核实分数或名次漂移。
- **不适用**：
  - 根据榜单名次差距直接推断某单一模型改动的因果效应（快照差值不是受控配对实验）。
  - 替代本地指标实现测试（先用 `official-metric-parity`）。

## 操作步骤

1. **固定原始快照与校验和**：对原始 JSON/CSV（及可选 HTTP 响应头文本）计算字节数与 `SHA-256`，验证 `declared_count == len(entries)`（若存在声明条数字段）。
2. **用 `Decimal` 严禁浮点漂移**：按十进制字符串解析分数并拒绝 `NaN`/`Infinity`、重复 ID 与重复 JSON 键；所有差值与舍入核对（`half_up`/`half_even`）在 60 位十进制精度下执行。
3. **过滤合格记录与分量完整性**：按 `--filters`（如 `partition=test`、`is_final=true`）筛出参与计分的分母集合。多任务加权汇总若某条目缺失必需分量，严禁补 `0`，应标记 `incomplete_components` 并剔出分母（除非显式 `--allow-partial` 重归一且在报告注明）。
4. **严格分离观测字段与计算名次**：
   - `observed`：原始 `score`、原始 `display`、原始是否包含 `rank` 字段（`rank_field_present`）、提交时间与子分量。
   - `computed`：`rank_computed = 1 + count(严格更优者)`（并列共享最小名次）、`tie_count`、`rank_denominator`、`raw_gap_to_top`、`weighted_score`、`display_check`。
5. **成对核对与跨快照对比**：传 `--pair ID_A ID_B` 输出精确 `raw_delta`、`rounded_delta`、`raw_tie` 与 `position_gap`；传 `--compare-snapshot` 输出跨快照分数/名次变化。

## 输出格式与硬边界

- 输出 JSON：`snapshot_sha256`、`declared_vs_observed_counts`、`rank_method`、`observed_vs_computed_standings[]`、`pair_comparison`、`excluded_entries[]`、`interpretation_limit`。
- **硬边界**：
  - API/快照本身若不含 `rank` 字段，报告必须写明 `rank_field_present: false`，把名次标注为本地计算值，禁止伪装成官方返回字段。
  - 若展示值与原始值舍入结果冲突（`display_mismatch`），必须报错或剔除核对，不得默默采信其中之一。
  - 榜单分数与复算名次不代表因果模型效应；同一快照不同过滤范围会改变排名分母，必须随报告打印完整过滤条件。

## 随附脚本

```bash
# 运行内置自检（并列竞赛排名、未舍入差值、多任务加权、舍入冲突与重复 ID 拦截）
python -X utf8 -B scripts/reconcile_leaderboard.py --demo

# 复算单份原始 JSON 快照并对比两个目标条目
python -X utf8 -B scripts/reconcile_leaderboard.py \
  --snapshot <EVIDENCE_DIR>/leaderboard_raw.json \
  --headers <EVIDENCE_DIR>/leaderboard_headers.txt \
  --entries-key entries --count-key num_entries \
  --id-col id --score-col score_avg --direction higher \
  --filters partition=test is_final=true \
  --pair sub_a sub_b \
  --places 4 --rounding half_up \
  --out <WORK_DIR>/leaderboard_reconciled.json

# 多任务加权复算 CSV 快照
python -X utf8 -B scripts/reconcile_leaderboard.py \
  --snapshot <EVIDENCE_DIR>/scores.csv \
  --id-col model_id --weights '{"task_a": 0.4, "task_b": 0.6}' \
  --direction higher --normalize-weights \
  --out <WORK_DIR>/weighted_standings.json
```
