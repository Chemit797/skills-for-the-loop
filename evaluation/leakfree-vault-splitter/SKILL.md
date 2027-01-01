---
name: leakfree-vault-splitter
description: Build lineage-aware train/dev/ood_diag/vault data splits grouped by entity, study, scaffold, and parent-child derivation, strip labels into public_blind tables, run 12 isolation/zero-overlap audits, and admit new external rows without mutating frozen split SHA-256.
metadata:
  origin: self-built
  version: "1.0"
  tags:
    - evaluation
    - data-split
    - leakage-audit
---

# 无泄漏血缘切分与封存保险库

按实体、研究、骨架/分组及派生血缘做传递闭包切分，产出去标签盲测查询表与校验封存的 `vault`，以 12 项审计阻断泄漏，并支持冻结后安全准入新数据。

## 何时用 / 何时不用

- **适用**：
  - 建立新的研发评估集（`dev`）、分布外诊断集（`ood_diag`）与终选锁封集（`vault`）。
  - 数据存在同一实体多条观测、同研究多批、派生子集或血缘父子关系，随机切分会虚高分数。
  - 冻结划分后需要接入新增外部数据集或参考库，但不能破坏旧题单哈希。
- **不适用**：
  - 评估单次模型推理是否越权访问禁区路径（改用 `isolated-eval-runner`）。
  - 已有官方固定切分且无须重建隔离集。

## 操作步骤

1. **映射血缘列**：指定 `--id-col`、`--entity-col`、`--group-col`、`--study-col`、`--parent-col`（父子派生，支持 `;`/`,` 多父）、`--label-cols` 与可选 `--ood-studies`。缺失或模糊血缘的行保守隔离，不与训练集混放。
2. **执行闭包切分与封存**：运行 `split` 子命令，连通分量整体归入同一折（`train`/`dev`/`ood_diag`/`vault`），产出：
   - `public_blind/`：仅含去标签查询表、允许参考列表 `reference_allowlist.json` 与清单。
   - `truth/`：`dev` 与 `ood_diag` 真值。
   - `vault/`：`vault_truth.seal`（提供口令时使用 PBKDF2 + HMAC-SHA256 CTR 加密并校验 MAC；无口令时为哈希封存 `checksum_sealed`）与 `vault_meta.json`（仅存加盐口令哈希）。
   - `manifest.json`：冻结全部切分文件的 SHA-256。
3. **运行 12 项隔离审计**：对输出目录运行 `audit`，必须 `12/12 PASS`（覆盖行 ID、实体、分组、研究、祖先-后代闭包、盲测无标签、查询计数一致、参考表无禁区实体、缺失血缘隔离、保险库完整性、冻结清单哈希与盲测目录无多余文件）。
4. **冻结后准入新外部数据**：运行 `admit` 将新表写入独立目录 `admissions/<admission_id>/`，按冻结实体/分组/研究/血缘自动路由为 `admit_train_pool`、`admit_external_eval` 或 `quarantine_conflict`，并断言冻结 `manifest.json` 中全部 SHA-256 零变动。

## 输出格式与硬边界

- 输出目录包含 `public_blind/`、`truth/`、`vault/`、`registry.jsonl`、`manifest.json`、`audit_report.json`；准入另写 `admissions/<id>/admission_report.json`。
- **硬边界**：
  - 任何祖先被划入评估/保险库，其全部后代必须一并隔离；不得为凑样本量拆开同血缘分量。
  - `public_blind/` 严禁出现任何真值列、私钥文件或内部派生标签。
  - 冻结 `manifest.json` 一旦生成不得原地改写；新增数据只能通过 `admit` 增量挂载。
  - Python 标准库加密仅用于工程隔离与防误读；高对抗场景仍需配合操作系统权限隔离或成熟密码库（如 AES-GCM）。若某类稀缺样本无法独立分配给 `vault`，须如实记录 `NO_COVERAGE`，不得伪造覆盖。

## 随附脚本

```bash
# 运行内置端到端自检（切分 + 12/12 审计 + 外部准入冲突隔离 + 泄漏负例拦截）
python -X utf8 -B scripts/vault_splitter.py --demo

# 执行血缘闭包切分并口令封存 vault（口令从环境变量读取，避免留在命令历史）
python -X utf8 -B scripts/vault_splitter.py split \
  --input <DATA_DIR>/dataset.csv \
  --out <EVAL_ROOT>/v1.0 \
  --id-col id --entity-col entity_id --group-col group_id \
  --study-col study_id --parent-col parent_id \
  --label-cols target,aux_label \
  --ood-studies study_ext_a \
  --passphrase-env EVAL_VAULT_KEY \
  --seed 2026

# 单独重跑 12 项零重叠/隔离审计
python -X utf8 -B scripts/vault_splitter.py audit --eval-root <EVAL_ROOT>/v1.0

# 准入新增外部数据并校验冻结文件 SHA-256 零变动
python -X utf8 -B scripts/vault_splitter.py admit \
  --eval-root <EVAL_ROOT>/v1.0 \
  --new-data <DATA_DIR>/external_batch.csv \
  --admission-id batch_01 \
  --dataset-kind external_eval
```
