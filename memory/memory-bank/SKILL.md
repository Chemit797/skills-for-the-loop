---
name: memory-bank
description: 初始化并维护零数据库、轻量级 Markdown Memory Bank（projectBrief、activeContext、decisionLog、progress、systemPatterns），用于跨会话持久化研究项目状态。
license: MIT
metadata:
  origin: curated-open
  inspired_by: memory-bank pattern
  version: "1.0.0"
  tags:
    - memory
    - markdown
    - persistence
    - context
---

# 轻量 Markdown Memory Bank

用 5 个职责正交的 Markdown 文件保存项目目标、当前焦点、决策日志、进度和系统模式，在不引入数据库的情况下实现跨会话状态延续。

## 何时用 / 何时不用

- 用：中长期研究项目、多日开发任务或需要多会话持续更新的项目记忆底座。
- 用：希望所有状态可随 Git 评审、可 grep、可读写、无额外服务依赖。
- 不用：一次性短脚本或当天结束即弃用的探索目录。
- 不用：存放原始数据、大表格、完整实验指标明细（实验明细用 `experiment-lineage`）。
- 不用：替代带 SHA-256 校验和过期时间的交接单（用 `context-handoff`）。

## 操作步骤

1. 初始化：运行 `init_memory_bank.py --target <PROJECT_DIR>/memory-bank --project-name <NAME>`，生成 5 个 LF 编码模板文件（已存在的文件默认跳过，防止覆盖已有状态）。
2. 新会话启动时按固定顺序读取：
   - `projectBrief.md`：项目目标、边界、主指标和约束（低频修改）。
   - `systemPatterns.md`：目录结构、常用命令与硬规范（低频修改）。
   - `decisionLog.md`：已批准的关键决策与失效标记（仅追加）。
   - `activeContext.md`：当前唯一焦点、已验证变更、未核阻塞与下一步（每次收尾更新）。
   - `progress.md`：完成项（带证据）、进行中、排队项与风险（阶段收尾更新）。
3. 每次关键改动或会话结束前只更新发生变化的文件：
   - 新决策追加到 `decisionLog.md`，旧决策改为 `superseded` 而非删除。
   - 动态运行状态只写 `activeContext.md`，避免污染 `projectBrief.md` 或 `AGENTS.md`。
4. 定期运行 `--check` 确认 5 个文件齐全、非空且为 LF 换行。
5. 当某个文件变臃肿时，把已完成历史移入 `docs/archive/`，把可复用排障经验提炼为 `compound-knowledge` 卡片。

## 输出格式与硬边界

- 固定 5 个文件，职责不可混放：
  - `projectBrief.md`（目标与边界）
  - `activeContext.md`（当前焦点与下一步）
  - `decisionLog.md`（仅追加决策表：ID/日期/决策/批准人/证据/状态）
  - `progress.md`（完成/进行中/待办/风险）
  - `systemPatterns.md`（布局、命令与硬规则）
- 无数据库、无向量库依赖，纯 UTF-8 LF Markdown。
- 未附证据路径或回执的事项不得标为已完成。
- 不要在 Memory Bank 中写入密钥、个人本地绝对路径或整段原始日志。

## 随附脚本

`scripts/init_memory_bank.py`（纯 Python 3.10+ 标准库）：

```bash
# 1. 运行内置示例（临时目录）
python -X utf8 -B scripts/init_memory_bank.py --demo

# 2. 在目标目录初始化 5 个文件（默认跳过已存在文件）
python -X utf8 -B scripts/init_memory_bank.py \
  --target <PROJECT_DIR>/memory-bank \
  --project-name <PROJECT_NAME>

# 3. 校验完整性与 LF 换行
python -X utf8 -B scripts/init_memory_bank.py \
  --target <PROJECT_DIR>/memory-bank \
  --check
```
