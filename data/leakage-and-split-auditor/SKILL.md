---
name: leakage-and-split-auditor
description: 审计 train/val/test（CSV/TSV/JSONL）数据划分中的 ID/实体/研究/批次/时间重叠、双向配对伪重复 (a,b) vs (b,a) 与衍生血缘祖先泄漏。
metadata:
  origin: self-built
  version: "1.0.0"
  tags:
    - leakage
    - split-audit
    - pseudo-replication
    - validation
---

# 数据划分泄漏与伪重复审计（leakage-and-split-auditor）

对多份或单表分列的数据划分文件执行六类泄漏与伪重复检查，产出分级告警报告（`PASS` / `WARN` / `FAIL`）并支持门禁退出码。

## 何时用 / 何时不用

**适用：**
- 训练、调参或本地评估前，核验 `train`/`val`/`test` 是否存在实体、供体、研究或批次交叉。
- 涉及时间外推任务时，确认 `train` 时间戳未落入或越过 `val`/`test` 起点。
- 涉及成对关系/扰动/对比样本时，检测 `(a,b)` 与 `(b,a)` 反向配对伪重复与跨集合泄漏。
- 存在增强样本、子采样或二创派生表时，沿 `lineage` 或 `parent_id` 追溯共同根祖先泄漏。

**不适用：**
- 盘点目录文件 SHA-256 与字段字典（改用 `dataset-profiler-catalog`）。
- 检查目标矩阵量纲、掩码与基线分数（改用 `measurement-sanity-check`）。
- 仅查看单细胞矩阵分布或散点图（改用 `h5ad-web-explorer`）。

## 操作步骤

1. **映射划分输入与审计键名**
   - 分文件模式传入 `--train`、`--val`、`--test`；单表模式传入 `--single <FILE> --split-col <COL>`。
   - 按任务语义显式声明：样本主键 `--id-col`、分组实体 `--entity-cols`、研究/批次 `--study-cols`、时间列 `--time-col`、成对列 `--pair-cols colA,colB`、血缘列 `--lineage-col` 及父子链 `--parent-col`（配合 `--id-col` 使用）。
2. **运行审计并接入可选门禁**
   - 离线探索时直接查看报告明细；写入 CI 或训练启动前检查脚本时追加 `--fail-on-error`，遇任意 `FAIL` 项立即返回退出码 `1`。
   - 需要留存审计凭证时追加 `--json-out <AUDIT_JSON>`。
3. **按严重级别处置发现**
   - **`FAIL`**（ID 重叠、实体重叠、时间倒置、跨集相同/反向配对、共同血缘或根祖先）：必须重做分组/时间/血缘切分，不得直接进入训练对比。
   - **`WARN`**（跨集同研究/同批次、同集内双向 `(a,b)`/`(b,a)` 配对、精确同时间戳）：核实是否符合实验协议；如评估声称“跨研究泛化”，批次/研究重叠也须升级为阻断项。

## 输出格式与硬边界

- **输出产物**：标准输出分级摘要及可选 JSON 报告（含 `overall_status`、`split_counts`、`pair_summary`、`summary`、`findings` 与重叠样例）。
- **硬边界**：
  - 双向配对审计会同时报告有向行数 `directed_rows` 与无向去重对数 `unique_undirected_pairs`；**不得把正向与反向配对当成两次独立实验计数**。
  - 若留出集未提供血缘列或时间列，脚本仅检查显式传入的字段，不能把“未传列无告警”解释为“无血缘/无时间泄漏”。
  - 所有输入文件严格只读，脚本不自动改写或删行修复划分。

## 随附脚本

- `scripts/audit_splits.py`：纯标准库实现，支持 `.csv`、`.tsv`、`.jsonl` 与 `--demo`。

```bash
# 1) 合成泄漏演示（覆盖实体/时间/反向配对/血缘四类检查）
python scripts/audit_splits.py --demo

# 2) 三分文件完整门禁审计
python scripts/audit_splits.py \
  --train <DATA_DIR>/train.csv \
  --val <DATA_DIR>/val.csv \
  --test <DATA_DIR>/test.csv \
  --id-col sample_id \
  --entity-cols donor_id,subject_id \
  --study-cols study,batch \
  --time-col timestamp \
  --pair-cols item_a,item_b \
  --lineage-col lineage_id \
  --parent-col parent_id \
  --json-out <OUT_DIR>/split_audit.json \
  --fail-on-error

# 3) 单表分列审计
python scripts/audit_splits.py \
  --single <DATA_DIR>/all_splits.jsonl \
  --split-col fold_name \
  --entity-cols group_id \
  --fail-on-error
```
