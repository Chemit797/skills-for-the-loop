---
name: context-handoff
description: 生成有边界的一页式跨会话、跨模型（额度切换）或多人交接清单与 JSON 清单，实时计算产物 SHA-256、区分已核与未核项、记录过期时间与唯一负责人，禁止倾倒数千行原始对话日志。
metadata:
  origin: self-built
  version: "1.0.0"
  tags:
    - handoff
    - context
    - continuity
    - multi-agent
---

# 跨会话有边界交接

把会话切换、模型额度耗尽或多人接力时的关键状态压缩为一份一页式 Markdown 与可校验的 JSON 清单。

## 何时用 / 何时不用

- 用：模型额度切换、会话接近上限、多人接手同一实验或分支、阶段性暂停需要可复核断点时。
- 用：接手方需要先核对产物摘要与未核事项，再决定是否重跑或写入时。
- 不用：只需继续当前会话的短跟进，无需交接责任人。
- 不用：试图把整段聊天历史或数千行日志原样粘贴给下一位执行者。
- 不用：替代长期决策日志或实验谱系账本（分别使用 `memory-bank` 与 `experiment-lineage`）。

## 操作步骤

1. 确定唯一字段来源：仅从当前已保存的决策、回执、配置和产物中提取事实，不要把聊天口头推断写成已验证结论。
2. 编写交接输入 JSON（如 `handoff_spec.json`），至少填写：
   - `handoff_id`：全局唯一标识（字母数字与 `-_.:`）。
   - `created_at` 与 `expires_at`：必须带显式时区（如 `+08:00` 或 `Z`），且 `expires_at` 晚于 `created_at`。
   - `owner`、`receiver` 与 `stop_reason`（`quota_exhausted` / `session_limit` / `owner_switch` / `user_stop` / `waiting_resource` / `milestone_pause` / `other`）。
   - `goal` 与唯一 `next_action`（含 `action` 和 `done_when`）。
   - `active_decisions`：每条含 `id`、`scope`、`summary`、`authority`（谁批准）。
   - `artifacts`：项目内相对 POSIX 路径（禁止 `..` 与符号链接）、`kind`、`role`。
   - `verified_checks`（必须附 `evidence`）与 `unverified_checks`（必须附 `reason`）。
3. 运行 `pack_handoff.py` 实时计算产物 SHA-256 与字节数，输出 `HANDOFF.md` 和 `handoff_manifest.json`。
4. 把两个文件交给接手方；接手方启动前先运行 `--verify`，仅在 `ok: true`（未过期且摘要一致）时按 `next_action` 执行。
5. 若 `--verify` 报告 `expired`、`missing` 或 `mismatch`，先停止写入并核对差异来源，不得基于旧清单覆盖结果或重复提交。

## 输出格式与硬边界

- 输出固定为两份文件：`HANDOFF.md`（<= 120 行，适合一页读完）与 `handoff_manifest.json`（含 `schema_version`、`created_at`、`expires_at`、`timezone`、`owner`、`stop_reason`、 live SHA-256 与字节数）。
- **禁止原始长日志倾倒**：若 `raw_transcript`、`transcript_dump`、`full_chat_log` 或 `kind: "transcript"` 附件超过默认阈值（200 行或 64 KiB），脚本直接报错拒绝；改写为摘要并标注关键行号范围。
- **强制区分已核与未核**：`verified_checks` 无证据直接失败；SSH 超时、待拉取日志、未确认进程一律放入 `unverified_checks`。
- **单负责人与单下一步**：每份交接只能有一名 `owner` 和一项 `next_action`，防止多个会话并行抢写同一路径。
- **拒绝不安全路径**：不接受绝对路径、`..` 穿越、反斜杠路径或符号链接/重解析点。

## 随附脚本

`scripts/pack_handoff.py`（纯 Python 3.10+ 标准库，无外部依赖）：

```bash
# 1. 运行内置合成示例（临时目录）
python -X utf8 -B scripts/pack_handoff.py --demo

# 2. 从 spec JSON 生成一页式 HANDOFF.md 与 handoff_manifest.json
python -X utf8 -B scripts/pack_handoff.py \
  --spec <PROJECT_DIR>/handoffs/spec.json \
  --root <PROJECT_DIR> \
  --out-dir <PROJECT_DIR>/handoffs/latest

# 3. 接手前校验是否过期及所有产物 SHA-256 是否匹配
python -X utf8 -B scripts/pack_handoff.py \
  --verify <PROJECT_DIR>/handoffs/latest/handoff_manifest.json \
  --root <PROJECT_DIR>
```
