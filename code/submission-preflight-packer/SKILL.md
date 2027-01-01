---
name: submission-preflight-packer
description: 提交前与归档最终闸门：校验 CSV/TSV/JSONL/JSON 模式、行数、必填列与 ID 精确顺序、NaN/Inf/空值、可选 truth_read=false 回执断言、SHA-256 绑定及独立备份恢复核验（拒绝仅硬链接声明）。
metadata:
  origin: self-built
  version: "1.0.0"
  tags:
    - preflight
    - submission
    - verification
    - backup-restore
---

# 提交前预检与独立恢复验收

在提交或归档前执行严格的数据契约校验、回执绑定检查与独立恢复比对，把工程格式、真值边界、科学结论与备份可恢复性拆开验收。

## 何时用 / 何时不用

- **何时用**
  - 准备向外部平台、评测方或合作方提交 CSV/TSV/JSONL/JSON 结果包。
  - 需要断言候选文件绑定了确切的 SHA-256、有效授权窗与 `truth_read=false` 检查回执。
  - 归档后需要证明备份是独立副本且可解包恢复，而不是共享 inode 的硬链接。
- **何时不用**
  - 探索阶段的中间草稿，或替代科学评估指标与交叉验证本身。
  - 对未解压/未支持的二进制专有格式直接宣称模式已通过（缺失可选库时会诚实标记未核验）。

## 操作步骤

1. **运行格式与契约预检**：执行 `preflight_check.py check`，传入 `--artifact`、必填列 `--required-cols`、ID 列 `--id-col` 以及基准顺序文件 `--expected-ids`；脚本检查行数、唯一性、精确行顺序与 NaN/Inf/空值。
2. **绑定回执与授权边界**：若存在验证/授权回执，加上 `--receipt` 与 `--require-truth-read-false`、`--require-auth`，确认 `truth_read` 为显式布尔 `false`、摘要与当前文件字节完全一致且授权未过期。
3. **分离多道门状态**：使用 `--keep-gates-separate` 确认回执将 `scientific_verdict`、`delivery_status`、`submission_authorized` 作为独立字段保存；工程通过不得自动视为批准提交。
4. **写出预检清单**：用 `--manifest-out <MANIFEST_JSON>` 原子保存 `artifact_sha256`、`size_bytes`、行列统计与各门结果。
5. **验收独立备份与恢复**：将候选包备份到独立存储路径或归档包后，运行 `preflight_check.py verify-restore` 比对隔离恢复副本（或从 `.zip`/`.tar.gz` 安全解包到临时目录后的副本）的 SHA-256 与字节大小。
6. **拒绝伪独立备份**：若备份与主文件共享 `(st_dev, st_ino)` 或仅为硬链接声明，直接判为 `FAIL_NOT_INDEPENDENT_BACKUP`，必须补做真实独立副本与恢复校验。

## 输出格式与硬边界

- **预检清单关键字段**：`status`（`PASS`/`FAIL`）、`checked_at_utc`、`artifact_sha256`、`size_bytes`、`format`、`row_count`、`schema_status`、`checks`、`gates`、`errors`、`warnings`。
- **恢复回执关键字段**：`status`（`PASS`/`FAIL_NOT_INDEPENDENT_BACKUP`/`FAIL_DIGEST_MISMATCH`）、`restore_verified`、`expected_sha256`、`restored_sha256`、`same_file_or_hardlink`、`same_device_warning`、`archive_member_verified`。
- **硬边界**
  - 本脚本只核验契约、摘要与恢复一致性，**不**执行上传动作，也不替人做科学采纳决策。
  - 对 `.zip`/`.tar*` 解包内置路径穿越防护，拒绝包含 `..` 或绝对路径的归档成员。
  - 同设备不同 inode 仅算本地复制，默认附带 `same_device_warning`；跨设备/异地存储才算强独立备份。
  - 若文件为未知/无依赖支持的二进制格式，默认标记 `unverified_binary` 并失败（除非显式 `--hash-only`）。

## 随附脚本

```bash
# 提交前预检并绑定回执与授权
python -X utf8 -B scripts/preflight_check.py check \
  --artifact <ARTIFACT_FILE> \
  --required-cols id,score \
  --id-col id \
  --expected-ids <EXPECTED_IDS_FILE> \
  --expected-rows 100 \
  --receipt <VALIDATION_RECEIPT_JSON> \
  --require-truth-read-false \
  --keep-gates-separate \
  --require-auth <AUTH_JSON> \
  --manifest-out <MANIFEST_JSON>

# 验证独立恢复副本（拒绝硬链接冒充备份）
python -X utf8 -B scripts/preflight_check.py verify-restore \
  --manifest <MANIFEST_JSON> \
  --primary <PRIMARY_ARTIFACT> \
  --restored <RESTORED_COPY> \
  --receipt-out <RESTORE_RECEIPT_JSON>

# 验证归档包（安全解包到隔离临时目录后校验摘要）
python -X utf8 -B scripts/preflight_check.py verify-restore \
  --manifest <MANIFEST_JSON> \
  --archive <BACKUP_ZIP_OR_TAR_GZ> \
  --archive-member submission.csv

# 运行内置演示（覆盖合格预检、NaN/顺序错误拦截、硬链接拒收与 zip 安全恢复）
python -X utf8 -B scripts/preflight_check.py --demo
```

### 退出码

- `0`：预检或恢复验收通过，或 `--demo` 自检通过。
- `1`：契约/摘要/回执校验失败，或恢复副本非独立备份。
- `2`：文件缺失、格式无法解析或参数无效。
