---
name: paired-slice-decomposer
description: Join candidate and parent per-item score CSV/JSONL on exact IDs, compute paired delta and bootstrap CI, decompose gains into 4 exact quadrants summing to total delta, slice metadata safely with --slice without rerunning inference, and flag worst-subgroup regressions.
metadata:
  origin: self-built
  version: "1.0"
  tags:
    - evaluation
    - error-analysis
    - slicing
---

# 配对差值四象限拆解与切片诊断

将候选与父本的逐题评分表按精确 ID 对齐，计算配对差值与自助法区间，把总增益精确拆解为四个互斥象限，并免重跑推理定位最差退化子群。

## 何时用 / 何时不用

- **适用**：
  - 已知总分变化，需要定位究竟是“救回原来没中的题”、“丢掉原来命中的题”，还是“共同命中内的名次/幅度移动”。
  - 需要在研发集上按难度、协议、来源或属性交叉切片，排查局部退化是否被均值掩盖。
  - 在不重跑模型推理的前提下复核多种切片假设。
- **不适用**：
  - 对终选锁封集（`vault`）做任意小切片反复探测（会诱导对终选集过拟合）。
  - 评估器本身尚未完成与官方口径对拍（先跑 `official-metric-parity`）。

## 操作步骤

1. **精确 ID 连接**：使用 `--candidate` 与 `--parent`（CSV 或 JSONL）在 `--id-col` 上一对一连接；存在重复 ID 直接报错终止，未匹配 ID 默认报错（除非显式 `--allow-unmatched` 并查看报告中的缺失列表）。
2. **明确命中阈值与无定义处理**：通过 `--hit-threshold`（默认 `0.0`）划分命中/未命中（适用于检索 MRR、二分类与连续正值指标）。任一侧为 `NaN`/`None` 的题目单独计入 `undefined_rows`，从配对分母中剔除并透明汇报，不得填 `0.0`。
3. **验证四象限精确守恒**：对总有效样本 `N`，按 `(parent_hit, cand_hit)` 拆解为：
   - `both_hit_shift`：双方都命中时的分值变化
   - `rescued_only`：父本未中、候选命中
   - `lost_only`：父本命中、候选未中
   - `neither`：双方均未命中时的分值变化
   脚本断言四项对总均值的贡献之和严格等于 `mean(cand - parent)`（误差 `< 1e-12`）。
4. **计算配对 Bootstrap 区间**：用 stdlib 随机重抽样（默认 `1000` 次，固定 `--seed`）输出 `ci_low`/`ci_high` 与 `p_win`（重抽差值严格大于 `0` 的比例）。
5. **安全切片与最差子群报警**：用 `--slice` 传入受限 AST 安全表达式（禁用函数调用/属性访问/`eval`），配合 `--group-by` 列出所有达到 `--min-group-n` 的子群，并按对齐后差值升序标记最差退化子群。

## 输出格式与硬边界

- 输出 JSON：`join_summary`、`overall`（含 `mean_delta`、`ci_low`、`ci_high`、`p_win`、`quadrants`、`quadrant_sum_check`）、`subgroups`、`worst_regressions`、`undefined_rows`。
- **硬边界**：
  - `p_win` 是重抽差值严格大于 `0` 的比例，**不是**假设检验 p 值；两个完全相同的方法会得到 `p_win = 0.0`。
  - 严禁把四象限各自的象限内均值直接相加冒充总差值；必须使用以总有效样本 `N` 为分母的贡献值 `sum(d_i)/N`。
  - 若使用固定名次计算的检索指标重抽样，须注明重抽期间未重新全局排名。
  - `--slice` 只用于开发诊断集；终选集仅保留汇总结论。

## 随附脚本

```bash
# 运行内置自检（含四象限精确求和、NaN 隔离、安全切片与注入拦截）
python -X utf8 -B scripts/slice_decompose.py --demo

# 全量配对拆解并按多个元数据列排查最差退化子群
python -X utf8 -B scripts/slice_decompose.py \
  --candidate <WORK_DIR>/cand_per_item.csv \
  --parent <WORK_DIR>/parent_per_item.csv \
  --metadata <DATA_DIR>/dev_meta.csv \
  --id-col item_id --score-col score --direction higher \
  --hit-threshold 0.0 --group-by protocol,difficulty \
  --n-boot 2000 --seed 2026 \
  --out <WORK_DIR>/slice_report.json

# 按安全表达式定向切片（无需重跑推理）
python -X utf8 -B scripts/slice_decompose.py \
  --candidate <WORK_DIR>/cand_per_item.jsonl \
  --parent <WORK_DIR>/parent_per_item.jsonl \
  --id-col item_id --score-col mrr \
  --slice "protocol == 'B' and difficulty != 'easy'"
```
