---
name: multi-agent-workspace-guard
description: 在多 Agent 共享工作区中通过纯 Python 标准库锁文件与原子替换防止并发冲突，提供实验 ID 原子预约、带 TTL 的路径编辑租约与单关闭者 closeout-lock。
metadata:
  origin: self-built
  version: "1.0.0"
  tags:
    - multi-agent
    - locking
    - lease
    - atomic-id
---

# 多 Agent 共享工作区防冲突守卫

用轻量、跨平台的 JSON 状态文件与原子锁文件，杜绝共享工作区里的实验 ID 撞车、并发改文件与多人同时收尾。

## 何时用 / 何时不用

- **何时用**
  - 两个及以上 Agent 或终端会话会同时向同一登记表、代码目录或输出批次写入。
  - 需要原子分配唯一实验/设计编号，或记录冲突改号历史。
  - 收尾阶段必须保证只有唯一 closeout owner 修改汇总状态或关闭批次。
- **何时不用**
  - 单人、单会话、无并发写冲突的小任务（无需引入额外锁状态）。
  - 跨主机分布式集群调度（请使用项目自身队列或数据库事务）。

## 操作步骤

1. **选定共享状态文件**：在项目公共协调路径指定 `--state <STATE_JSON>`（所有参与方必须指向同一文件），并统一 `--owner <AGENT_ID>`。
2. **先预约再建目录/写登记**：运行 `id_lease.py reserve` 原子申请唯一实验 ID；若指定 `--requested-id` 已被他人占用，脚本拒绝并提示下一个可用 ID，禁止私自复用旧号。
3. **写文件前申请编辑租约**：运行 `id_lease.py acquire --path <REL_PATH> --owner <AGENT_ID> --ttl 1800`；租约自动检测目录前后缀重叠冲突（如 `src/` 与 `src/train.py`）。
4. **随时只读查状态**：其他 Agent 先运行 `id_lease.py status` 查看当前活跃租约、预约列表与收尾锁（默认严格只读）。
5. **完成即释放**：写入结束并校验后运行 `release`；如遇异常强制回收他人租约，必须同时提供 `--force --reason "<原因>"`，系统会追加审计事件而不擦除历史。
6. **单一收尾锁**：执行汇总、打包或批次关闭前运行 `closeout-lock --action acquire --scope <BATCH_ID> --owner <AGENT_ID>`，同一 scope 同时仅允许一名关闭者持有。

## 输出格式与硬边界

- **状态文件结构**：`schema_version`、`updated_at_utc`、`counters`、`reservations`、`leases`、`closeout_locks`、`events`（追加式审计事件列表）。
- **并发与原子性**
  - 使用 `O_CREAT | O_EXCL` 创建 `<state>.lock` 并写入随机持有令牌；释放锁前校验令牌，避免误删他人锁。
  - 状态写入使用同目录临时文件 + `flush` + `os.fsync` + `os.replace`，避免半写入 JSON 损坏。
- **硬边界**
  - 这是**协作式**应用层锁，仅对遵守流程的调用方有效，不能阻止绕过脚本直接写文件的进程。
  - `stale` 锁超时抢占仅在 `--stale-lock-seconds` 后触发并写入审计日志；不确定是否仍在写入时先核实进程。
  - 冲突改号通过 `--reassign-from` 追加勘误事件，不删除原有预约痕迹。

## 随附脚本

```bash
# 原子预约实验 ID（自动分配）
python -X utf8 -B scripts/id_lease.py reserve --state <STATE_JSON> --prefix EXP --owner agent-a --purpose "baseline"

# 申请冲突改号记录（原号保留于事件日志）
python -X utf8 -B scripts/id_lease.py reserve --state <STATE_JSON> --prefix EXP --requested-id EXP002 --owner agent-b --reassign-from EXP001

# 申请/释放/查看路径编辑租约（含 TTL）
python -X utf8 -B scripts/id_lease.py acquire --state <STATE_JSON> --root <PROJECT_DIR> --path src/train.py --owner agent-a --ttl 1800
python -X utf8 -B scripts/id_lease.py status --state <STATE_JSON>
python -X utf8 -B scripts/id_lease.py release --state <STATE_JSON> --root <PROJECT_DIR> --path src/train.py --owner agent-a

# 单关闭者 closeout-lock
python -X utf8 -B scripts/id_lease.py closeout-lock --state <STATE_JSON> --action acquire --scope batch-01 --owner closer-1 --ttl 3600
python -X utf8 -B scripts/id_lease.py closeout-lock --state <STATE_JSON> --action release --scope batch-01 --owner closer-1

# 运行内置演示（含多线程并发预约无重号验证）
python -X utf8 -B scripts/id_lease.py --demo
```

### 退出码

- `0`：操作成功、状态查询完成或 `--demo` 自检通过。
- `1`：发生 ID 冲突、活跃租约冲突、越权释放或 closeout-lock 已被他人持有。
- `2`：参数错误、锁获取超时或状态文件损坏。
