---
name: isolated-eval-runner
description: Execute candidate inference against a read-only public_blind directory, record input/output SHA-256, guard forbidden vault paths via mtime/size/hash snapshots and optional Linux strace verification, emit GREEN or RED STAMP.json, and generate AGENT_EVAL_INTERFACE.md.
metadata:
  origin: self-built
  version: "1.0"
  tags:
    - evaluation
    - isolation
    - audit-stamp
---

# 受守卫隔离推理与印记器

在只读 `public_blind` 视图下启动候选推理命令，核验输入输出哈希、禁区路径快照与可选 `strace` 读取轨迹，仅在合同与隔离全部通过时签发 `GREEN` 印记。

## 何时用 / 何时不用

- **适用**：
  - 对候选模型执行本地盲测或终选前锁封推理，防止误读真值或篡改盲测输入。
  - 给新成员或外部 Agent 交付统一推理接口规范 `AGENT_EVAL_INTERFACE.md`。
  - 在 Linux 节点审计已捕获的 `strace` 文件访问日志。
- **不适用**：
  - 划分训练集/保险库（改用 `leakfree-vault-splitter`）。
  - 评判模型科学优劣或决定是否采用（`GREEN` 仅表示工程隔离与输出合同通过）。

## 操作步骤

1. **生成接口合同**：先运行 `init-interface` 产出 `AGENT_EVAL_INTERFACE.md`，明确推理命令参数、只读输入目录、禁止触碰路径、输出格式要求与 `STAMP.json` 字段。
2. **执行受守卫推理**：调用 `run` 子命令包裹 `<MODEL_CMD>`，脚本按以下顺序执行：
   - 推理前采集 `--blind-dir` 与全部 `--forbidden-paths` 的文件清单（路径、大小、`mtime_ns`、SHA-256），检查盲测目录内无指向禁区的符号链接及可疑真值文件。
   - 剥离敏感环境变量（如 `*VAULT_KEY*`、`*LOCKED_KEY*`），以只读约定启动子进程。
   - 推理后复核盲测目录未被修改、禁区目录零变动、退出码为 `0` 且输出非空。
   - 若指定 `--expected-ids` / `--required-cols`，校验行 ID 集合严格匹配（无缺失/多余/重复）。
   - 若提供 `--strace-log`（或在 Linux 启用 `--use-strace`），解析文件类系统调用确认零禁区路径访问。
3. **检查 `STAMP.json` 结论**：只有所有检查项均为真才写出 `GREEN` 并返回退出码 `0`；任一失败写 `RED`、保留 `failure_reasons` 并返回非零退出码。
4. **门禁下游评分**：下游评分器必须先核验 `STAMP.json` 的 `status == "GREEN"` 且 `output_sha256` 与实际提交文件一致；`RED` 一律拒绝评分并保留现场调查。

## 输出格式与硬边界

- 输出 `<STAMP_OUT>`（JSON）：`status`（`GREEN`/`RED`）、`failure_reasons`、`input_manifest_sha256`、`output_sha256`、`blind_dir_integrity`、`forbidden_guard`、`strace_audit`、`output_contract`、`elapsed_seconds`、`isolation_note`。
- **硬边界**：
  - `GREEN` 不等于高分，也不等于获准提交正式包；它只证明合同与受守卫隔离检查通过。
  - 在非 Linux 平台或无 `strace` 权限时，必须如实记录 `strace_audit.status = "not_available_platform"`，不得伪造内核级验证通过。
  - 本脚本是可审计的工程守卫，不等同于针对恶意代码的强内核沙箱；涉及不可信代码需配合容器/VM/用户权限隔离。
  - 禁区路径若发生变化，必须先停工调查原因，不得重跑覆盖 `RED` 印记。

## 随附脚本

```bash
# 运行内置自检（正常 GREEN、篡改禁区 RED、strace 正常/泄漏拦截、接口模板生成）
python -X utf8 -B scripts/isolated_runner.py --demo

# 生成标准化接口文档
python -X utf8 -B scripts/isolated_runner.py init-interface \
  --out <WORK_DIR>/AGENT_EVAL_INTERFACE.md \
  --eval-name <PROJECT_EVAL> --blind-dir <EVAL_ROOT>/public_blind

# 受守卫执行候选推理并签发 STAMP.json
python -X utf8 -B scripts/isolated_runner.py run \
  --blind-dir <EVAL_ROOT>/public_blind \
  --forbidden-paths <EVAL_ROOT>/vault <EVAL_ROOT>/truth \
  --output <WORK_DIR>/preds/cand_dev.csv \
  --stamp-out <WORK_DIR>/preds/cand_dev.STAMP.json \
  --expected-ids <EVAL_ROOT>/public_blind/dev_queries.csv \
  --id-col id --required-cols id,pred_score \
  --model-name cand_v1 --split dev --env-id env_v1 \
  -- <MODEL_CMD> --queries <EVAL_ROOT>/public_blind/dev_queries.csv --out <WORK_DIR>/preds/cand_dev.csv

# 单独审计已有 Linux strace 日志
python -X utf8 -B scripts/isolated_runner.py verify-strace \
  --log <WORK_DIR>/infer.strace \
  --forbidden-paths <EVAL_ROOT>/vault
```
