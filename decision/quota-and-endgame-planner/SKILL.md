---
name: quota-and-endgame-planner
description: Plan remaining full iteration rounds from deadline, parallel or serial prep paths, and delivery margins; allocate scarce compute and submission quotas between safe exploitation and exploration; set endgame freeze cutoffs; and enforce five decoupled authorization gates.
metadata:
  origin: self-built
  version: "1.0"
  tags:
    - planning
    - quota
    - endgame
    - gates
    - scheduling
---

# 配额与终局规划器

用倒排时间、并行/串行准备路径与五个解耦门禁，统筹剩余迭代轮数、稀缺算力/提交配额与终局冻结线。

## 何时用 / 何时不用

- **何时用**：项目启动排期、评分器或基线延误、外部反馈窗口即将关闭、算力/提交次数吃紧，或进入终局最后 1–2 轮。
- **何时用**：需要在「保住安全退路」与「探索高信息候选」之间硬性切分预算，防止「Delivery 全绿误当科学通过/外部提交授权」。
- **何时不用**：排查单个实验为何失败（改用 `failure-and-bottleneck-triage`）。
- **何时不用**：事前脑暴全部可能失败模式（改用 `pre-mortem`）。

## 操作步骤

1. **统一以小时盘点可用时间与准备路径**
   - 收集：`hours_left`（距最终截止）、`scorer_hours`（评分器剩余工时）、`baseline_hours`（首条基线剩余工时）、`extra_prep_hours`（数据/环境阻塞）、`delivery_margin_hours`（最终打包+复核+上传+等待+人工确认+缓冲）、`round_hours`（一轮完整的评分+解释+修改+复测耗时）。
   - 若评分器与基线可无冲突并行，取 `prep_hours = max(scorer_hours, baseline_hours) + extra_prep_hours`；若争用算力或人力，取 `prep_hours = scorer_hours + baseline_hours + extra_prep_hours`。
   - 若存在更早的**外部反馈关闭窗口**（`feedback_cutoff_hours`），必须对其单独再算一次剩余轮数。

2. **计算剩余完整轮数与最迟准备截止线**
   - 核心公式：`full_rounds = max(0, floor((hours_left - prep_hours - delivery_margin_hours) / round_hours))`。
   - 保留 `N` 轮所需的准备最迟完成点（距当前小时数）：`prep_deadline_for_N = hours_left - delivery_margin_hours - N * round_hours`。
   - 按 `full_rounds` 自动分档策略：
     - `>= 2`（`multi_round`）：先跑最容易推翻主假设的对照，再用真实耗时刷新估算。
     - `== 1`（`single_round`）：只重评会改变选择的父项与 1 个有力挑战者，保住原包，停开新搜索。
     - `== 0`（`freeze_only`）：立即停实验，优先校验可交付退路与选件权限；若 `hours_left < delivery_margin_hours`（`past_cutoff`），立刻列出仍可完成的最小步骤与后果。

3. **切分稀缺算力与提交配额（Exploit vs Explore）**
   - 先锁死 `min_safe_reserve`（用于最终验证、回退打包与终选提交的不可动用配额）。
   - 可支配配额按阶段分配：多轮期保留安全开发/验证份额与高信息探索份额；单轮期将探索压缩到至多 1 次可回退动作；冻结期全部转入安全验证与最终交付。
   - **禁止**无剩余退路配额时耗尽最后一次外部提交或关键 GPU 时段。

4. **设定终局冻结时间线**
   - 按倒排输出四个硬节点：`last_explore_start`（最后一次探索启动线）、`code_freeze`（停止改代码/改切分）、`packaging_and_dryrun`（隔离环境重跑提交入口）、`fallback_lock`（锁定已验证退路版本并核对选件人）。

5. **逐项核验五个解耦门禁（禁止互相代替）**
   - `compute_auth`：是否有授权消耗本轮算力预算？
   - `scientific_go`：科学对照与统计证据是否支持正式采纳？
   - `exploratory_admission`：是否仅准许「探索性/完整对照运行」（当 `scientific_go=false` 时须显式记 `adoption_recommended=false`）？
   - `delivery_pass`：隔离打包、格式校验、摘要与端到端读回是否通过？
   - `external_submit_auth`：是否有明确人工授权向外部提交，且 `delivery_pass=true`、剩余提交配额 `> 0`、尚未过截止线？

6. **用真实耗时迭代刷新**
   - 每完成一轮，用实测 `round_hours` 与 `delivery_margin_hours` 替换预估值并重跑规划脚本；发现无法保住既定轮数时立即降级阶段。

## 输出格式与硬边界

输出一份决策排期卡（支持脚本 JSON 或文本表格）：
- `full_rounds`、阶段档位（`multi_round` / `single_round` / `freeze_only` / `past_cutoff`）、并行/串行 `prep_hours`、保留 `N` 轮的最迟准备时间点
- 若有早期反馈窗口，单独列出第二张倒排结果
- 算力与提交配额拆分：`safe_exploit` / `explore` / `locked_reserve`（保证三者之和 `<= total_quota`）
- 终局冻结节点表（距当前剩余小时）
- 5 门禁独立状态表 + 允许动作 + 阻断理由

硬边界：
- **禁止**将 `delivery_pass=true` 视为 `scientific_go=true` 或「模型更优」。
- **禁止**将 `exploratory_admission=true` 当作正式采纳或外部提交依据。
- **禁止**在缺乏明确 `external_submit_auth`、`delivery_pass=true`、剩余配额或超时情况下放行外部提交。
- **禁止**重复计算并行任务或漏扣上传、平台等待、人工确认与缓冲工时。

## 随附脚本

`scripts/round_planner.py` 仅依赖 Python 3.10+ 标准库（`argparse`/`json`/`math`/`sys`/`pathlib`）：

```bash
# 运行内置多场景演示（并行 vs 延误 vs 单轮 vs 冻结 + 五门禁矩阵）
python -X utf8 -B scripts/round_planner.py --demo

# 按实际排期与配额计算（并行准备 + 早期反馈窗口 + 门禁 JSON 核验）
python -X utf8 -B scripts/round_planner.py \
  --hours-left 120 --scorer-hours 24 --baseline-hours 8 --prep-mode parallel \
  --delivery-margin-hours 24 --round-hours 24 \
  --feedback-cutoff-hours 72 --feedback-margin-hours 12 \
  --compute-quota 20 --submit-quota 6 --min-safe-reserve 2 \
  --gates-json <PROJECT_DIR>/gates.json --format json
```
