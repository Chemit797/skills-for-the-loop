---
name: dataset-profiler-catalog
description: 扫描数据集目录或单张表格，自动生成字段数据字典（类型、缺失率、唯一值与单位占位符）、SHA-256 文件清点表，并标记重名文件、归一化别名冲突与重复内容。
metadata:
  origin: self-built
  version: "1.0.0"
  tags:
    - dataset
    - catalog
    - sha256
    - data-dictionary
---

# 数据集目录盘点与数据字典（dataset-profiler-catalog）

递归扫描 `<DATA_DIR>` 或单张表格，产出字段字典（含 `units` 占位符）、流式 SHA-256 清单及重名/别名冲突报告。

## 何时用 / 何时不用

**适用：**
- 新数据入库或版本交接前，建立文件级 SHA-256 清单与字段类型/缺失概览。
- 排查跨子目录的同名文件、大小写/分隔符别名碰撞、内容完全相同的重复拷贝。
- 为跨表字段对齐准备可手工回填 `units` 的标准化 `dictionary.csv`。

**不适用：**
- 检查单细胞矩阵表达分布、嵌入散点与面板基因覆盖（改用 `h5ad-web-explorer`）。
- 审计训练/验证/测试划分泄漏与反向配对（改用 `leakage-and-split-auditor`）。
- 校验预测值量纲、NaN/Inf 与 Sanity 基线（改用 `measurement-sanity-check`）。

## 操作步骤

1. **确定扫描范围与大文件哈希策略**
   - 明确目标目录 `<DATA_DIR>`、递归深度 `--max-depth`（默认 `6`）与可选扩展名白名单 `--include-ext`。
   - 存在超大归档文件时，传入 `--skip-hash-mb <MB>` 跳过超阈值文件哈希并在清单中保留显式状态标记。
2. **执行扫描并保留已有单位标注**
   - 若项目已有手工补全单位的 `dictionary.csv`，通过 `--preserve-units <OLD_DICT_CSV>` 自动继承已填写的 `units`，避免重跑覆盖人工记录。
   - 支持 `.csv`、`.tsv`、`.json`、`.jsonl`（纯标准库）及 `.parquet`（若环境含 `pandas`）。
3. **复核三类冲突告警**
   - **重名与内容重复**：核对 `duplicate_filenames` 与 `duplicate_sha256_content`，确认副本是否为历史快照或误拷贝。
   - **别名碰撞**：核对 `filename_alias_collisions`（如 `samples-v2`、`Samples` 等归一化同名）及 `column_alias_collisions`（如 `sample_id` vs `sample-id` vs `SampleID`）。
   - **单位占位符**：将 `dictionary.csv` 中所有 `<TBD>` 补齐为真实物理/统计单位（如 `UMI_count`、`log1p_CP10k`、`uM`）。

## 输出格式与硬边界

- **输出产物**（写入 `--out-dir`）：
  - `catalog.json`：含 `meta`、`inventory`、`dictionary`、`collisions` 全量结构化结果。
  - `catalog.md`：便于阅读的冲突摘要、SHA-256 清单与字段字典摘录。
  - `dictionary.csv`：含 `file, column, dtype, rows_scanned, non_null, missing, missing_ratio, unique_count, unique_capped, example, units`。
- **硬边界**：
  - 对 `<DATA_DIR>` 严格只读，输出目录应与原始数据目录分离。
  - `<TBD>` 仅为待填占位符，脚本不会猜测单位或覆盖已有人工单位。
  - 超出 `--max-rows` 的大表会标注 `rows_truncated=true` 与 `unique_capped=true`，不能把截断统计误写成全量值。
  - 目录盘点通过不代表数据质量、许可合规或评估划分已通过。

## 随附脚本

- `scripts/profile_dataset.py`：纯标准库核心实现，支持 `--demo` 自检。

```bash
# 1) 临时目录合成演示（不污染当前工作区）
python scripts/profile_dataset.py --demo --out-dir <OUT_DIR>/demo_catalog

# 2) 扫描数据集目录并继承历史 units
python scripts/profile_dataset.py \
  --input <DATA_DIR> \
  --out-dir <OUT_DIR>/catalog \
  --max-depth 6 \
  --max-rows 50000 \
  --skip-hash-mb 512 \
  --preserve-units <OUT_DIR>/prev_dictionary.csv

# 3) 仅盘点表格扩展名
python scripts/profile_dataset.py \
  --input <DATA_DIR> \
  --include-ext .csv,.tsv,.jsonl \
  --out-dir <OUT_DIR>/tables_catalog
```
