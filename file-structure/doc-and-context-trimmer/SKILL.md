---
name: doc-and-context-trimmer
description: 扫描 AGENTS.md、CLAUDE.md、RUNBOOK.md 及配置文件的行数膨胀（超过 150 行）、内嵌动态状态/时间戳/过期豁免和冗长散文，输出分离规则、CURRENT.md 与归档历史的瘦身方案。
metadata:
  origin: self-built
  version: "1.0.0"
  tags:
    - context-budget
    - agents-md
    - documentation
    - trimming
---

# 文档与上下文瘦身审计

扫描每次会话都会注入上下文的入口规则文件与配置文件，识别膨胀、易变状态、过期豁免和冗长散文，并给出具体的三桶拆分方案。

## 何时用 / 何时不用

- 用：每次新会话启动变慢、代理频繁忽略硬规则、或 `AGENTS.md` / `CLAUDE.md` / `RUNBOOK.md` 超过 150 行时。
- 用：规则文档里混入“当前进度、最新分数、PID、历史日期记录、临时豁免”等易过期内容时。
- 不用：审计工作区链接断裂或受保护文件哈希（使用 `workspace-lint-auditor`）。
- 不用：自动删除文档内容（本脚本只输出瘦身计划，删除与迁移需人工或代理确认后执行）。

## 操作步骤

1. 运行 `check_context_bloat.py --dir <PROJECT_DIR>`（可用 `--files` 指定额外文件，`--today YYYY-MM-DD` 固定过期豁免参考日期）。
2. 查看扫描结果中每份文件的行数、字符数（估算 token 开销）与四类处理桶：
   - **Keep in rule doc (`keep_rules`)**：长期不变的目录边界、硬禁令与固定入口命令，留在 `AGENTS.md` / `CLAUDE.md`。
   - **Move to `CURRENT.md` (`move_to_current`)**：当前焦点、正在运行任务、最新指标、有效临时豁免与待办，迁入可覆写的 `CURRENT.md`。
   - **Move to `docs/archive/` (`move_to_archive`)**：带历史日期的旧结论、已过期豁免（早于 `--today` 的豁免/临时放行）和 >=25 行内联大表，迁入归档目录并仅留链接。
   - **Condense in place (`condense_in_place`)**：连续 >=4 行的长段落、>=35 行的内嵌代码块、超长单行（>240 字符）、重复条目与套话填充词，压缩为短条目。
3. 执行拆分后，让 `CLAUDE.md` 仅做简短入口指向 `AGENTS.md`，避免两份长文件重复维护。
4. 在 CI 或收尾检查中加 `--strict` 重跑，直到入口规则文件均回到 `<= 150` 行（推荐 `< 100` 行）且无 `stale_waiver` 错误。

## 输出格式与硬边界

- **默认扫描范围**：根目录 `AGENTS.md`、`CLAUDE.md`、`RUNBOOK.md`，以及根目录与 `configs/` 下的 `.toml` / `.yaml` / `.yml` / `.json`（单文件 <= 2 MB）。
- **阈值默认**：`--warn-lines 100`、`--max-lines 150`、`--max-chars 6000`。
- **关键检测项**：行数膨胀、过期豁免（`stale_waiver`，判为 `error`）、内嵌时间戳/动态状态关键词、历史日期引用、密集散文段、超大代码块/大表、超长单行与重复要点。
- **只读与安全**：不会修改被扫描文件；仅当显式传入 `--out` 时写入报告文件。
- **退出码**：默认仅输出报告返回 `0`；传入 `--strict` 且存在膨胀或 `error` 时返回 `1`。

## 随附脚本

`scripts/check_context_bloat.py`（纯 Python 3.10+ 标准库）：

```bash
# 1. 运行内置示例（验证膨胀、过期豁免与三桶拆分）
python -X utf8 -B scripts/check_context_bloat.py --demo

# 2. 扫描指定项目并输出 Markdown 瘦身方案
python -X utf8 -B scripts/check_context_bloat.py --dir <PROJECT_DIR>

# 3. 严格模式输出 JSON 报告
python -X utf8 -B scripts/check_context_bloat.py \
  --dir <PROJECT_DIR> \
  --max-lines 150 \
  --json \
  --strict
```
