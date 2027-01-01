---
name: statistical-analysis
description: Run rigorous statistical checks including normality skewness and kurtosis proxies, variance ratios, paired effect sizes (Cohen's d and rank-biserial), bootstrap confidence intervals, power or MDE estimates, and Benjamini-Hochberg FDR or Bonferroni multiplicity corrections without relying on bare p-values.
license: MIT
metadata:
  origin: curated-open
  inspired_by: K-Dense-AI/scientific-agent-skills
  version: "1.0"
  tags:
    - statistics
    - effect-size
    - bootstrap
    - fdr
    - power
---

# 统计严谨检验

对成对实验、多组对比与多重假设家族执行前提假设检查、效应量与置信区间估计、检验力/MDE 计算及多重检验校正，杜绝裸 p 值决策。

## 何时用 / 何时不用

- **何时用**：比较两个方案在相同样本/折上的配对得分、同时筛选多个假设或消融子集、评估样本量是否足够检出目标增益。
- **何时用**：审稿或决策前需要判断一个「p < 0.05」结果究竟是稳健信号还是小样本噪音/假发现。
- **何时不用**：需要排查统计单元是否独立、是否存在混杂或数据泄漏（先用 `scientific-critical-thinking`）。
- **何时不用**：仅核查单项报告陈述与原始回执文件是否一致（改用 `red-team-audit`）。

## 操作步骤

1. **确认独立统计单元与检验设计**
   - 明确哪一层是真正独立的采样单位（主体/供体/折/独立种子），禁止将非独立子采样直接展平做配对检验。
   - 若为同一批样本上的 `A` vs `B`，优先用成对差值 `d = B - A`；明确检验方向（双侧默认）与实际最小有意义效应量（SESOI）。

2. **执行分布与方差前提检查**
   - 检查差值分布的偏度（skewness `g1`）、超额峰度（excess kurtosis `g2`）及 Jarque-Bera 近似正态性指标；检查两组方差比（`var_ratio = max/min`）。
   - 若 `n < 15`、`|g1| > 1.0`、`|g2| > 2.0`、`JB` 提示偏离正态或 `var_ratio >= 4.0`，**禁止**单靠参数 t 检验，必须并列非参数秩次统计与 bootstrap 区间。

3. **计算效应量与不确定性区间（而非裸 p 值）**
   - 参数效应量：配对 Cohen's `dz`（以及小样本无偏 Hedges' `gz`）。
   - 非参数效应量：Wilcoxon 符号秩双列相关 `r_rb`（范围 `[-1, 1]`）。
   - 不确定性：对均值与中位数差值做带固定种子的 bootstrap 百分位置信区间（默认 `n_boot >= 2000`），检查区间是否跨越 `0` 以及是否包含 SESOI。

4. **执行检验力 / 最小可检效应（MDE）评估**
   - 根据当前 `n`、`alpha` 与目标 `power`（默认 `0.80`）计算两类值：当前样本可检出的最小标准化效应 `MDE_dz`，以及检出指定 `target_dz` 所需的最小样本量 `required_n`。
   - 若实测效应低于 `MDE_dz` 且置信区间宽跨零，只能判为「检验力不足、无法定论」，不得判「无差异」。

5. **对同一族检验做多重比较校正**
   - 列出本次研究族内**所有**已执行的比较（含负结果和未入报告的试探），计算 Benjamini-Hochberg FDR（`q` 值）、Holm-Bonferroni 与 Bonferroni 校正值。
   - 探索性筛选优先看 BH FDR，高代价确认性决策或强家族错误控制看 Holm/Bonferroni。

6. **按联合规则下判（禁用裸 p 值）**
   - 只有同时满足「校正后显著（或确认性达标）+ 效应方向一致且有实际量级 + 置信区间与前提假设无严重冲突」才标记为 `supported`。
   - 原始 `p < alpha` 但校正后不显著，或效应极小/CI 贴零，标为 `stat_only_fragile`。

## 输出格式与硬边界

输出精简统计判定卡（或直接保留脚本 JSON 输出）：
- 样本量 `n`、独立单元定义、假设检查摘要（`skewness`, `excess_kurtosis`, `jb_p`, `var_ratio`, 建议参数/非参数路径）
- 配对指标：均值/中位差、`dz` / `gz`、`r_rb`、bootstrap 95% CI（均值与中位数）、原始参数/非参数 p 值
- 多重校正表：原 `p`、`p_bonferroni`、`p_holm`、`q_bh`、判定标签
- 检验力：`MDE_dz`（按当前 `n`、`alpha`、`power`）与目标效应所需 `required_n`
- 最终判定：`supported` / `stat_only_fragile` / `underpowered_inconclusive` / `null_or_opposite` / `assumption_violation_use_nonparam`

硬边界：
- **严禁**仅凭裸 `p < 0.05` 作出采纳、发布或机制成立的结论。
- **严禁**事后删减对比族以压低 BH/Bonferroni 的分母 `m`。
- **严禁**将 `p >= 0.05` 解释为「证明两模型相等」或「零效应」。
- 脚本输出中的正态/t/Wilcoxon 检验为纯标准库数值实现；若极端小样本需精确排列分布，注明并补充精确置换检验。

## 随附脚本

`scripts/stat_checks.py` 仅依赖 Python 3.10+ 标准库（`math`/`statistics`/`random`/`csv`/`json`/`argparse`）：

```bash
# 运行内置合成样例（含假设检查、效应量、bootstrap CI、检验力/MDE、多重校正）
python -X utf8 -B scripts/stat_checks.py --demo

# 对 CSV 成对列运行检验（可用 --group-col 对多假设族自动做 BH/Bonferroni 校正）
python -X utf8 -B scripts/stat_checks.py --input <DATA_DIR>/paired.csv --col-a baseline --col-b candidate --group-col fold_family --n-boot 5000 --format json

# 仅对给定 p 值列表做 BH FDR / Holm / Bonferroni 多重校正
python -X utf8 -B scripts/stat_checks.py --pvalues 0.004,0.021,0.048,0.19 --alpha 0.05

# 估算指定样本量下的 MDE 与目标 dz 所需样本量
python -X utf8 -B scripts/stat_checks.py --power-n 12 --target-dz 0.5 --alpha 0.05 --power 0.80
```
