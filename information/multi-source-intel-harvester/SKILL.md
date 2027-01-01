---
name: multi-source-intel-harvester
description: 执行面向科研竞赛与技术基准的全漏斗多源情报收集与分诊，覆盖 GitHub 仓库元数据与 README（绝不运行不可信代码）、技术博客、榜单非空 description 字段以及 Discord/论坛讨论，去重并识别同 commit 分叉、空壳仓库、陈旧项、无关赛事与二手传闻，输出可直接喂给 research-roundup 的优先级阅读队列。
metadata:
  origin: self-built
  version: "1.0.0"
  tags:
    - information
    - intelligence
    - triage
    - deduplication
---

# 多源情报收集与分诊

将 GitHub 仓库、技术博客、榜单非空说明栏与社区讨论汇总为去重、分级、可核验的阅读队列，供下游 `research-roundup` 深读使用。

## 何时用 / 何时不用

- **何时用**：阶段性全网摸底；收到一批混杂仓库、链接、榜单摘录或群聊整理稿，需先过滤噪声再投入精读；需对比旧清单找出真正新增或更新的信源。
- **何时不用**：仅需追踪已知清单的跨快照版本/摘要差异时用 `source-watch-diff`；需提取赛制与指标规则时用 `task-rule-extractor`；单篇论文精读用 `paper-intensive-reading`；已分诊完的信源核查与综述撰写交给 `research-roundup`。

## 操作步骤

1. **安全采样（严禁执行不可信代码）**
   - GitHub 仓库仅拉取浅元数据、最新 commit SHA、目录树、README 及小体积文档（例如 `git clone --depth 1 --no-checkout <REPO_URL>` 或平台 API）；不运行任何脚本、notebook、安装钩子，不自动下载大权重或 Release 资产。
   - 技术博客、发布日志、包说明页与数据集卡抓取原文文本与发布时间/更新日期，保留原始 URL 与抓取时间。
2. **提取榜单与社区信源**
   - 榜单仅重点抽取非空 `description` 字段：区分含公开配方/外链的有效说明与极短代号（如版本号标签），记录分数所属面板与快照时间。
   - Discord/论坛讨论区分原帖直引（`verbatim=true`）与二手转述（`relay`/`rumor`）；缺失截图、未登录可见原文或仅有观点的条目必须标记未核实。
   - 社区用户名与榜单队伍名仅靠同名对齐时，一律标注“未确认同一人/队”。
3. **落盘候选 JSON/JSONL**
   - 将各渠道记录统一整理到 `<PROJECT_DIR>/intel_candidates.jsonl`（每行含 `source_type`、`channel`、`url` 或 `repo`、`head_commit`、`last_commit_at`、`file_count`、`has_code`、`evidence_tier`、`task`、`description` 等已知字段，未知留空）。
   - 若存在上期清单，准备 `<PROJECT_DIR>/prev_manifest.json`（含 `canonical_key`、`head_commit`/`content_hash`/`updated_at`）。
4. **运行分诊脚本**
   - 调用 `scripts/triage_sources.py` 完成 URL/仓库键归一化、跨渠道去重、异常标记与优先级打分，同时导出 Markdown 预览和给 `research-roundup` 的 JSON 队列。
5. **复核折叠项与交接**
   - 人工抽查 `skip` 列表中 `same_commit_fork`（确认主根仓库选择无误）、`empty_shell`、`stale`、`unrelated_task` 与 `secondhand_unverified` 项。
   - 将 `P0` 与 `P1` 项的 JSON 队列移交 `research-roundup` 执行主张级核验；保留被跳过项及原因以便追溯。

## 输出格式与硬边界

- **标准输出**：
  - `meta`：基准时间（UTC）、陈旧阈值、原始条数、去重数与重复合并数。
  - `summary`：按优先级（`P0`/`P1`/`P2`/`P3`/`skip`）与标记类型计数。
  - `queue`：每条含 `canonical_key`、`source_type`、`evidence_tier`、`manifest_state`、`head_commit`、`fork_of`、`status_flags`、`reasons`、`next_action`。
- **硬边界**：
  - 绝不执行外部仓库代码，也不在未获明确授权时下载大型数据或模型权重。
  - 分数必须绑定作用域（如 `local` 与 `official_val` 分开记录），严禁把作者本地分写成官方榜分。
  - `same_commit_fork` 仅依据相同 commit SHA 或明确无分叉增量的 `fork_of` 判定；不要把同源快照写成“高度一致的独立实现”。
  - 二手转述与无截图传闻不得直接进入 `P0` 或当作既定事实传播；必须在 `evidence_tier` 与 `status_flags` 中显式降级。
  - 仅在 `manifest` 已覆盖的前提下报告 `new`/`updated`；缺历史清单时标记 `no_manifest`。

## 随附脚本

```bash
# 运行内置合成样例（验证分叉、空壳、陈旧、无关赛事、榜单说明与未核实传闻分诊）
python -X utf8 -B scripts/triage_sources.py --demo

# 导出 Markdown 阅读队列并同步输出供 research-roundup 使用的 JSON 队列
python -X utf8 -B scripts/triage_sources.py \
  --input <PROJECT_DIR>/intel_candidates.jsonl \
  --manifest <PROJECT_DIR>/prev_manifest.json \
  --target-task <TASK_ID> \
  --target-keywords <KW1,KW2> \
  --stale-days 45 \
  --format markdown \
  --output <PROJECT_DIR>/reading_queue.md \
  --output-json <PROJECT_DIR>/reading_queue.json

# 直接输出纯 JSON
python -X utf8 -B scripts/triage_sources.py --input <PROJECT_DIR>/intel_candidates.jsonl --format json
```

- 核心参数：`--as-of <ISO_8601>` 固定时间基准以保证可复现；`--stale-days` 默认 `45`。
- 常见退出码：`0` 正常完成；`2` 输入缺失、JSON 格式错误或参数非法。
- 依赖：仅 Python 3.10+ 标准库，无第三方依赖。
