---
name: objective-timeline-digest
description: 基于产物与回执时间戳构建 UTC 加可配置本地时区偏移的客观时间线，显式分离 event_time、scored_time 与 first_observed_time，排除未核实群聊声明并生成仅含事实证据的日/周进展摘要。
metadata:
  origin: self-built
  version: "1.0.0"
  tags:
    - logs
    - timeline
    - timezone
    - digest
---

# 客观时间线与进展摘要

从带证据引用的产物与回执时间戳生成双时区客观时间线及日/周摘要，彻底隔离未核实的聊天声明。

## 何时用 / 何时不用

- **何时用**：跨时区协作或竞赛复盘时核对提交发生日、出分日与首次观测日；撰写不含口头传闻的日报/周报；排查时区跨日导致的日期错位或时钟倒置异常。
- **何时不用**：核对原始 API 回执状态与汇总台账一致性时用 `receipt-and-run-reconciler`；收集与分诊社区讨论/谣言时用 `multi-source-intel-harvester`；比较两次来源快照内容变更时用 `source-watch-diff`。

## 操作步骤

1. **整理带时间戳与证据引用的事件源**
   - 准备 JSON、JSONL 或 CSV 事件表 `<PROJECT_DIR>/events.jsonl`，每条记录尽量提供：`id`、`event_type`、`source_kind`（如 `receipt`/`artifact`/`commit`）、`evidence_ref`（文件路径、提交 SHA 或回执 ID）、`verified`（布尔值）、`summary` 以及三个独立时间戳字段：`event_time`、`scored_time`、`first_observed_time`。
   - 所有时间戳必须使用带显式时区偏移的 ISO-8601 字符串（如 `Z` 或 `+08:00`），严禁填无时区裸时间。
2. **设定时区与时间窗口运行脚本**
   - 调用 `scripts/build_timeline.py`，用 `--tz-offset` 指定本地偏移（默认 `+08:00`），用 `--granularity {daily,weekly,both}` 选择摘要粒度，可选 `--window-start`/`--window-end` 按本地日期过滤。
3. **审查隔离项与时间异常**
   - 默认情况下，所有 `source_kind` 属聊天/转述/传闻（`chat`/`discord`/`slack`/`relay`/`rumor`/`note`/`hearsay`）、`verified=false` 或缺少 `evidence_ref` 的记录会被自动移入 `excluded_unverified`，不会污染正文时间线与日/周统计。
   - 检查 `anomalies`：`missing_timezone_offset`（拒绝猜时区）、`scored_before_event` 或 `observed_before_event`（因果倒置/时钟漂移）。
4. **发布事实摘要**
   - 正文同时保留 `UTC` 与本地双时间显示，并将日/周桶里的 `发生(event)`、`出分(scored)`、`首见(observed)` 三类计数分开汇报。
   - 仅在需要追溯“为何没写入”时附录 `excluded_unverified` 列表，且严禁在正文结论中引用未核实内容。

## 输出格式与硬边界

- **输出结构**：
  - `meta`：本地时区偏移、输入条数、入链客观事件数、排除未核实项数、时间异常数。
  - `timeline`：按主锚点排序，每项分别列出 `event_time`、`scored_time`、`first_observed_time` 的 `{utc, local}` 双格式、`score_lag_minutes`、`observe_lag_minutes` 与 `evidence_ref`。
  - `daily_digest` / `weekly_digest`：按本地日与 ISO 周分桶，分别统计 `event_count`、`scored_count`、`observed_count` 及其 ID 列表。
  - `anomalies` 与 `excluded_unverified`：分别记录时间异常和被隔离条目。
- **硬边界**：
  - **严禁混淆三类时间戳**：禁止用 `first_observed_time` 冒充 `event_time`，也禁止把跨日出分误记为当天提交。
  - 缺乏时区偏移的时间戳一律报入 `anomalies`，严禁静默假设为 UTC 或本地时间。
  - 默认严格关闭 `--include-unverified`；即便在审计排查时临时开启，输出中仍带 `verified: false` 标记，不得用作事实进度依据。
  - 退出码：`0` 正常生成（含异常/排除报告）；`2` 输入缺失、JSON/CSV 格式错误或时区偏移非法。

## 随附脚本

```bash
# 运行内置合成样例（含跨 UTC/本地午夜提交、时钟漂移异常与被隔离群聊声明）
python -X utf8 -B scripts/build_timeline.py --demo

# 按 +08:00 输出指定本地日期窗口的日/周 Markdown 摘要
python -X utf8 -B scripts/build_timeline.py \
  --input <PROJECT_DIR>/events.jsonl \
  --tz-offset +08:00 \
  --granularity both \
  --window-start 2026-06-01 \
  --window-end 2026-06-30 \
  --format markdown \
  --output <PROJECT_DIR>/timeline_digest.md

# 按 UTC 输出 JSON 供看板或周报流水线读取
python -X utf8 -B scripts/build_timeline.py \
  --input <PROJECT_DIR>/events.csv \
  --tz-offset Z \
  --format json \
  --output <PROJECT_DIR>/timeline.json
```

- 依赖：仅 Python 3.10+ 标准库，无第三方依赖。
