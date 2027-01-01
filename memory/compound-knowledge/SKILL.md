---
name: compound-knowledge
description: 将已解决的 Bug、负结果实验与反直觉结论沉淀为原子化 Markdown 知识卡（Symptom 到 Root Cause 到 Rejected Ideas 到 Reusable Rule 与 Exception 到 Verification），供后续任务检索复用。
license: MIT
metadata:
  origin: curated-open
  inspired_by: EveryInc/compound-engineering-plugin
  version: "1.0.0"
  tags:
    - knowledge-base
    - postmortem
    - negative-results
    - compounding
---

# 复合知识沉淀卡

把每次排查完的故障、失败消融和预期反转提炼成一张原子化 Markdown 知识卡，让下一次类似问题直接复用已验证的结论而不是重踩同一坑。

## 何时用 / 何时不用

- 用：定位到非显而易见的根因（数据泄漏、数值漂移、协议不一致、竞态、环境差异等）并已验证修复时。
- 用：某个看似合理的实验方向明确给出负结果或与直觉相反，值得阻止团队重复试错时。
- 用：动手启动新尝试前，先检索已有卡片确认约束与例外条件。
- 不用：一眼可见的拼写错误、临时网络抖动或尚未验证的猜测。
- 不用：记录流水账进度（用 `memory-bank`）或完整指标表（用 `experiment-lineage`）。

## 操作步骤

1. **先检索再写卡**：在 `<PROJECT_DIR>/docs/solutions/` 下按 `tags`、症状关键词或模块名检索，确认是否已有同根因卡片；已有则优先补充 `Exception` 或 `Verification`，不要新建重复卡。
2. **确认路径与命名**：按主题分类存为 `<PROJECT_DIR>/docs/solutions/<category>/<YYYY-MM-DD>-<slug>.md`（如 `data/`、`eval/`、`infra/`、`modeling/`）。
3. **填写固定五段结构**：
   - YAML frontmatter：`id`、`date`、`category`、`status`（`active` / `superseded`）、`tags`、`evidence_refs`。
   - `Symptom`：可观测现象、报错文本或反常指标变化（写清复现条件）。
   - `Root Cause`：被证据证实的根本原因，区分事实与推断。
   - `Rejected Ideas`：排查中尝试过但无效的假设及为何排除。
   - `Reusable Rule & Exception`：可执行规则（“做 X 前先核 Y”），以及已知不适用该规则的例外场景。
   - `Verification`：证明问题已关闭或负结果可复现的最小检查命令、指标或回执路径。
4. **控制原子粒度**：一张卡只讲一个根因或一个独立负结果；若同时发现两个问题，拆成两张互链的卡。
5. **维护生命周期**：新证据推翻旧规则时，不要静默删除旧卡；把旧卡 `status` 改为 `superseded` 并指向新卡 ID，保持经验谱系可追溯。

## 卡片模板

```markdown
---
id: SOL-001
date: <YYYY-MM-DD>
category: <data|eval|infra|modeling>
status: active
tags: [<tag1>, <tag2>]
evidence_refs: [<relative/path/to/receipt>]
---

# <一句话结论标题>

## Symptom
- <可观测现象与触发条件>

## Root Cause
- <已证实根因>

## Rejected Ideas
- <被排除的假设>：<排除依据>

## Reusable Rule & Exception
- Rule: <下次直接执行的判断或检查>
- Exception: <不适用条件或需要重新核验的边界>

## Verification
- `<CHECK_CMD>` -> <预期结果或证据路径>
```

## 输出格式与硬边界

- 单卡严格保持短小清晰（建议 40–90 行），禁止粘贴数千行堆栈或原始训练日志。
- 没有 `Verification` 或 `evidence_refs` 的猜想不得标记为 `status: active`。
- `Reusable Rule` 必须附带 `Exception`，防止局部经验被过度泛化为永久禁令。
- 不写入密钥、机器私有绝对路径或未脱敏数据样本。
