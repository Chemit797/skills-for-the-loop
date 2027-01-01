---
name: source-watch-diff
description: 对按观察时间排序的仓库、URL 与榜单快照执行跨快照增量追踪，按规范键精确区分真正的代码版本或内容摘要变更、瞬时不可达状态、重复导出以及新出现条目，并支持本地副本 SHA-256 校验与树差异/移动候选检测。
metadata:
  origin: self-built
  version: "1.0.0"
  tags:
    - information
    - snapshot
    - diff
    - tracking
---

# 来源快照增量追踪

按规范键对比前后多份离线快照，将真实内容/版本变化与瞬时不可达、重复导出、未观测项严格隔离。

## 何时用 / 何时不用

- **何时用**：周期性复扫同一批 GitHub 仓库、文档 URL 或榜单快照，需要确认哪些条目真正改了代码/摘要/排名，哪些只是暂时 `unreachable` 或重复导出；需核对本地归档副本与登记 SHA-256 是否一致。
- **何时不用**：首次大范围搜集并打分分诊陌生信源时用 `multi-source-intel-harvester`；对账平台提交 API 回执与 CSV/JSONL 台账时用 `receipt-and-run-reconciler`；汇总事件日/周进度时用 `objective-timeline-digest`。

## 操作步骤

1. **准备标准快照 JSON**
   - 每份快照顶层仅允许 `observed_at`（带秒与时区的 ISO-8601）、可选布尔值 `complete`（表示该次扫描是否完整覆盖清单）和 `rows` 数组。
   - 每行指定 `table`、`id` 与规范来源之一（`repo` / `url` / `entry_key`，三选一）；`status` 限 `listed`/`ok`/`unreachable`/`missing`/`unobserved`；可选固定版本 `version`、路径 `path`、`sha256`、`tree`、`local` 以及榜单字段 `score`/`rank`/`description`。
   - 严禁使用 `HEAD`/`main`/`master`/`latest` 等浮动版本标识（脚本会标记 `floating_version`）；JSON 对象内禁止重名键。
2. **按时间顺序运行差异比较**
   - 调用 `scripts/source_diff.py` 传入两份或多份快照，可加 `--base-dir` 限定安全根目录并拒绝符号链接/重解析点/路径穿越，或加 `--verify-local` 核算 `local` 副本 SHA-256。
   - 需给人类快速审阅时用 `--format markdown`；给自动化流水线消费时保留默认 `--format json`。
3. **分桶解读结果**
   - **`genuine_changes` / `changed_digest` / `field_deltas`**：仅当首尾快照均为 `ok`/`listed` 且版本可比时报告代码树增删、`move_candidates`、同路径摘要变更或榜单 `score`/`rank`/`description` 变更。
   - **`transient_or_uncomparable`**：凡涉及 `unreachable`/`unobserved`/`missing`/状态冲突的条目一律单独归类，**绝不**计入“已删除”或“无变化”。
   - **`duplicate_exports`**：同一 `observed_at` 完全相同的导出会自动折叠（`folded_snapshots`），快照内重复行标注 `duplicate_of`；同一时刻同表出现冲突内容直接报错退出。
   - **`only_after` / `only_before`**：仅当上一份快照 `complete: true` 时将新出现项标为 `confirmed_new`，否则标为 `newly_observed_incomplete`；缺席项同理区分 `removed_from_complete` 与 `unobserved_in_incomplete`。
4. **处置完整性问题**
   - 若 `issues` 非空（退出码 `1`），优先排查 `digest_conflict`、`tree_conflict`、`receipt_outside_tree`、`id_multiple_keys`、`floating_version` 或 `local_mismatch`。

## 输出格式与硬边界

- **输出结构**：
  - `comparison`：含 `genuine_changes`、`changed_digest`、`field_deltas`、`transient_or_uncomparable`、`duplicate_exports`、`only_after`/`only_before` 及完整性分类标签、`trees`（含 `move_candidates`）。
  - `history`：每个规范键跨全部快照的状态与版本轨迹。
  - `issues`、`same_receipt`、`same_name`、`same_hash_other_keys`、`snapshots`。
- **硬边界**：
  - 快照必须严格按 `observed_at` 递增排序，且时区偏移需在合法范围内。
  - 同一观察时刻、非同一导出且表名重叠直接拒绝，防止静默覆盖。
  - 不完整快照（`complete: false` 或缺省）中未出现的键只允许标为 `unobserved`/`newly_observed_incomplete`，严禁断言来源新增或删除。
  - `--verify-local` 仅校验明确根目录内的普通文件，遇链接、重解析点或越界路径即判 `unsafe`。
  - 退出码：`0` 无完整性问题；`1` 存在 `issues`（结果仍正常输出）；`2` 输入/JSON/排序/越界错误。

## 随附脚本

```bash
# 运行内置合成快照演示（覆盖实质变更、瞬时不可达、重复导出、榜单变化与新增 URL）
python -X utf8 -B scripts/source_diff.py --demo --format markdown

# 对比两份快照并输出 JSON 差异
python -X utf8 -B scripts/source_diff.py \
  <DATA_DIR>/snap_20260610.json \
  <DATA_DIR>/snap_20260612.json \
  --format json \
  --output <PROJECT_DIR>/source_diff_report.json

# 限定安全根目录并校验本地归档副本 SHA-256
python -X utf8 -B scripts/source_diff.py \
  --base-dir <DATA_DIR> \
  --verify-local \
  snap_20260610.json snap_20260612.json
```

- 依赖：仅 Python 3.10+ 标准库，无第三方依赖。
