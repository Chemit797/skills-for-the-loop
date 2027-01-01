---
name: receipt-and-run-reconciler
description: 将平台原始 API JSON 回执或运行日志与汇总 CSV/JSONL 台账严格对账，分离 uploaded、launching、published、published_blind、score_visible、cancelled、failed 状态，捕获账外已出分条目与陈旧缓存状态，并强制将本地代理分数与官方回执分表展示。
metadata:
  origin: self-built
  version: "1.0.0"
  tags:
    - logs
    - receipts
    - reconciliation
    - audit
---

# 平台回执与台账对账器

以平台原始 API JSON 回执作为官方状态的唯一真相源，与汇总 CSV/JSONL 台账逐条核对并严格隔离本地代理实验表。

## 何时用 / 何时不用

- **何时用**：异步/盲测提交门户返回新回执后更新台账；重试疑似悬而未决的上传之前确认原始 entry 状态；发布阶段总结前排查“账外已出分”“台账停在旧状态”或“本地分混入官方列”。
- **何时不用**：跟踪外部 GitHub 仓库或公开榜单快照变化时用 `source-watch-diff`；按 UTC 与本地时区生成客观事件日/周报时用 `objective-timeline-digest`；核查规则与指标定义时用 `task-rule-extractor`。

## 操作步骤

1. **汇集原始回执与汇总台账**
   - 从平台 API 拉取并原样落盘 JSON/JSONL 回执到 `<PROJECT_DIR>/receipts/`，保留每次轮询快照（含 `entry_id`、`status`、`blind`/`visibility`、`score`、`package_sha256`、`retrieved_at`、`panel`），严禁覆盖删除旧观测。
   - 准备汇总台账 `<PROJECT_DIR>/ledger.csv`（或 `.jsonl`/`.json`），要求每行显式标记 `scope`（`official` 或 `local`）；官方列仅填平台回执值，本地 CV/代理分仅填 `local_score`。
2. **对齐平台自定义状态枚举（如需要）**
   - 若门户返回非标准状态词，编写 `<PROJECT_DIR>/status_map.json` 将其映射到标准 7 态：`uploaded`、`launching`、`published`、`published_blind`、`score_visible`、`cancelled`、`failed`（未识别词落为 `unknown`）。
   - 注意保留正交维度：`is_terminal`（是否终态）与 `score_exposure`（`hidden`/`visible`/`none`），例如 `published_blind` 属终态但分数隐藏。
3. **运行对账脚本**
   - 调用 `scripts/reconcile_receipts.py` 传入一个或多个 `--receipts` 路径/目录与 `--ledger`；在 CI 或发布前门禁中加 `--strict` 让任意差异返回退出码 `1`。
4. **按差异类型逐项修正（只追加不抹除）**
   - `out_of_ledger_scored` / `out_of_ledger_entry`：把缺失的官方条目补录进台账。
   - `stale_cached_state`：按最新 `retrieved_at` 回执推进台账状态与分数，并保留先前观测时间戳。
   - `ledger_without_receipt`：向平台补抓原始回执或将该行降级为“无凭证待核”。
   - `score_mismatch` / `digest_mismatch` / `scope_contamination`：停用下游报表引用，查明并修正数据污染源。
   - `blind_score_unexpected` / `visible_score_missing`：人工核查原始 API 载荷，禁止自动覆盖。

## 输出格式与硬边界

- **强制三表分离**：
  - **表 1 官方回执真相表**：仅源自原始回执，列出 `entry_id`、`panel`、规范状态、`is_terminal`、`score_exposure`、`official_score`、快照数与 `status_trail`。
  - **表 2 本地代理实验表**：仅收录 `scope=local` 记录与 `local_score`，禁止与表 1 合并排名或共用得分列。
  - **表 3 对账差异表**：逐条列出差异类型（`kind`）、`entry_id` 与具体说明。
- **硬边界**：
  - 汇总 CSV 或人工笔记只是便捷索引，**永远不能**替代原始 API 回执充当官方真相。
  - 不得折叠状态：例如把 `published_blind` 写成 `launching` 或 `score_visible`，或把 `cancelled` 归并进 `failed`。
  - 同包重试前必须先对账原 `entry_id` 的权威状态；回执已存在或本地归档完成均不等于产物可独立恢复，需单独验证。
  - 退出码：`0` 正常（非 `--strict` 时）；`1` `--strict` 模式下检出差异；`2` 输入/状态映射/参数错误。

## 随附脚本

```bash
# 运行内置合成样例（覆盖全部 7 种状态、账外已出分、陈旧缓存、无回执台账与本地隔离表）
python -X utf8 -B scripts/reconcile_receipts.py --demo

# 严格对账并输出 Markdown 与退出码门禁
python -X utf8 -B scripts/reconcile_receipts.py \
  --receipts <PROJECT_DIR>/receipts/ \
  --ledger <PROJECT_DIR>/ledger.csv \
  --status-map <PROJECT_DIR>/status_map.json \
  --strict \
  --format markdown \
  --output <PROJECT_DIR>/reconcile_report.md

# 输出 JSON 报告供自动化脚本消费
python -X utf8 -B scripts/reconcile_receipts.py \
  --receipts <PROJECT_DIR>/receipts.jsonl \
  --ledger <PROJECT_DIR>/ledger.csv \
  --format json
```

- 其他参数：`--score-tol` 浮点比较容差，默认 `1e-9`；`--receipts` 可重复传多个文件或目录。
- 依赖：仅 Python 3.10+ 标准库，无第三方依赖。
