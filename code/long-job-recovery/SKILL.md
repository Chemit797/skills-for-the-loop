---
name: long-job-recovery
description: 在中断或超时后核查长任务的真实存活状态（绝不盲信缓存 running 文本），按 SHA-256 与字节大小盘点完整与损坏/缺失分片，记录 stop_origin 并生成增量续跑清单。
metadata:
  origin: self-built
  version: "1.0.0"
  tags:
    - recovery
    - checkpoint
    - shards
    - operations
---

# 长任务中断核查与增量续跑

先证实真实进程状态与已有分片完整性，再仅针对缺失或损坏分片生成增量续跑清单，避免盲目重启或覆盖健康产出。

## 何时用 / 何时不用

- **何时用**
  - 批处理、分片评估或长训练意外中断、失联或出现陈旧的 `running` / `RESOURCE_WAIT` 状态记录。
  - 需要区分“已完整且可保留”的输出分片与“零字节/截断/摘要不符/缺失”的分片。
  - 续跑前需要留存停机来源（`stop_origin`）与观察时间戳。
- **何时不用**
  - 单步秒级脚本，失败直接重跑成本极低。
  - 需要强制终止进程或管理共享目录锁（进程释放需独立授权，文件锁用 `multi-agent-workspace-guard`）。

## 操作步骤

1. **禁止盲信缓存状态**：收集期望分片清单 `<SHARDS_JSON>` 和历史状态文件 `<STATE_JSON>`（若有），把历史文本中的 `"running"` 视为待核实声明而非事实。
2. **安全探活**：运行 `check_job_survivors.py`，按 `--pid` 配合可选 `--expect-argv` 与 `--expect-start-ticks` 核对当前进程身份（Linux 读 `/proc`，Windows 调只读 `tasklist`，其他 POSIX 用只读探测），防止 PID 复用误判。
3. **盘点分片完整性**：脚本逐个核验每个期望分片的文件类型、字节大小与 SHA-256，划分 `intact`、`intact_no_expected_digest`、`corrupt_size`、`corrupt_sha256`、`missing`、`error`。
4. **明确停机来源**：通过 `--stop-origin` 或状态文件记录 `human_stop`、`agent_stop`、`resource_wait`、`expired_auth`、`dead_controller`、`crashed`（若授权时间已过期会自动标记 `auth_expired=true`）。
5. **生成增量续跑清单**：指定 `--resume-manifest-out`，仅将缺失与损坏分片写入 `shards_to_rerun`；保留分片及摘要写入 `preserved_shards`，并记录本次观察时间与探活置信度。
6. **人工复核后再派发**：若 `live_probe` 显示原任务可能仍在运行或无法核实（`unverifiable`），先停下确认，**不要**启动重复写入同一分片的替代控制器。

## 输出格式与硬边界

- **报告与续跑清单字段**：`observed_at_utc`、`cached_state`、`live_probe`（含 `status`、`probe_method`、`probe_confidence`）、`stop_origin`、`stop_origin_source`、`auth_expired`、`counts`、`shards`、`preserved_shards`、`shards_to_rerun`、`warnings`。
- **硬边界**
  - 脚本**严格只读**检查进程与分片：不发信号、不杀进程、不删除旧文件、不自动重启任务。
  - 若使用 `--no-hash`，输出标记为 `size_only_unhashed`，不可宣称分片已通过字节完整性校验。
  - 在非 `/proc` 平台上，缺少 `argv`/启动时间交叉验证时探活置信度最多为 `pid_alive_unverified_identity`，需人工二次确认。
  - 工程续跑成功仅代表产物齐全，不代表科学假设或评分门槛通过。

## 随附脚本

```bash
# 盘点分片、核查进程并生成增量续跑清单
python -X utf8 -B scripts/check_job_survivors.py \
  --expected-manifest <SHARDS_JSON> \
  --output-dir <OUTPUT_DIR> \
  --state-file <STATE_JSON> \
  --stop-origin dead_controller \
  --stop-note "controller heartbeat lost" \
  --resume-manifest-out <RESUME_JSON> \
  --report-out <RECOVERY_REPORT_JSON>

# 显式传入 PID 与命令行特征进行核验
python -X utf8 -B scripts/check_job_survivors.py \
  --expected-manifest <SHARDS_JSON> \
  --pid 12345 \
  --expect-argv "worker.py" \
  --stop-origin human_stop

# 运行内置演示（覆盖陈旧 running 状态、截断/损坏/缺失分片与过期授权）
python -X utf8 -B scripts/check_job_survivors.py --demo
```

### `--stop-origin` 可选值

- `human_stop` / `agent_stop` / `resource_wait` / `expired_auth` / `dead_controller` / `crashed` / `unknown`

### 退出码

- `0`：全部分片完整且无需续跑，或 `--demo` 自检通过。
- `1`：存在缺失/损坏分片、未核实的存活状态或已过期授权，需人工决策后续跑。
- `2`：清单格式错误或参数无效。
