---
name: experiment-lineage
description: 维护通用、仅追加的实验谱系账本（history.jsonl 与自动渲染的 DIRECTIONS.md），支持任意指标字典、分口径管理（local/official/external）、全状态记录与同口径父子差值计算。
metadata:
  origin: self-built
  version: "1.0.0"
  tags:
    - experiment-tracking
    - lineage
    - jsonl
    - reproducibility
---

# 通用实验谱系账本

用零数据库、仅追加的 `history.jsonl` 和确定性渲染的 `DIRECTIONS.md` 记录任意科研或机器学习项目的实验方向、父子关系与分口径指标差值。

## 何时用 / 何时不用

- 用：需要跨多轮实验追踪“从哪份底稿改了什么、相对父实验涨跌多少、哪些失败或未运行”时。
- 用：同时存在本地验证（`local`）、官方榜单（`official`）和外部回放（`external`）多套口径，必须防止混减时。
- 不用：临时草稿试探或尚未确定实验标识的随手打印。
- 不用：需要实时曲线看板或自动调度训练任务（本 skill 不训练、不打分、不上传）。
- 不用：替代跨会话交接清单（交给 `context-handoff`）或错误复盘卡（交给 `compound-knowledge`）。

## 操作步骤

1. 在项目中初始化账本：用 `init` 生成空的 `history.jsonl` 与初始 `DIRECTIONS.md`（推荐置于 `<PROJECT_DIR>/experiments/`）。
2. 为每批实验准备一个追加 JSONL 文件（每行一条 JSON 对象），必填字段：
   - `id`：唯一实验 ID（正则 `[A-Za-z0-9][A-Za-z0-9_.:-]*`）。
   - `parent_id`：根实验填 `null`，其余填已有 `id`（禁止自引用与环）。
   - `direction`：方向主题名（字符串，可随时新增，不设白名单）。
   - `change`：一句话说清“在什么底稿上实际改了什么”。
   - `status`：`scored` / `unrun` / `failed` / `identical_output` / `cancelled`。
   - `metrics`：按口径分桶 `{local: {...}, official: {...}, external: {...}}`，内部接受任意指标名与有限数值或 `null`。
   - `evidence_refs`：项目内相对 POSIX 路径、`https://...` 或 `source:<key>`。
   - 可选 `protocols`（按口径记录评测协议名）、`same_as`（仅 `identical_output` 校验同输出锚点）、`note`。
3. 运行 `append`：脚本先校验整张合并账本，确认无重复 ID、无环、状态与指标一致、路径未越界后，加锁原子追加到 `history.jsonl` 并重新渲染 `DIRECTIONS.md`。
4. 每次复核或提交前运行 `check`：验证 `history.jsonl` 合法且 `DIRECTIONS.md` 未被手工改写导致漂移。
5. 用 `query` 按 `--id`、`--direction`、`--scope`、`--status` 或 `--metric` 检索记录及其自动计算的 `deltas_vs_parent`。

## 输出格式与硬边界

- **严格同口径算差**：仅当父子实验同时包含同一 `scope`（`local`/`official`/`external`）且若均声明 `protocols[scope]` 则协议名相同时，才用 `Decimal` 计算 `child - parent` 差值；跨口径与跨协议差值留空。
- **状态与指标一致性**：
  - `scored` 必须至少包含一个有限数值指标。
  - `unrun`、`failed`、`cancelled` 严禁填入数值指标。
  - `identical_output` 必须提供 `same_as` 或证明等价的 `evidence_refs`；若与 `same_as` 同时包含某项指标且数值不同则报错。
- **仅追加不覆盖**：修正误录时新增记录并在 `note` 中引用原 ID，禁止就地篡改历史行或手改 `DIRECTIONS.md`。
- **零领域写死**：不预置指标名、任务阶段、数据规模或项目路径；任何指标字典均可直接接入。

## 随附脚本

`scripts/history.py`（纯 Python 3.10+ 标准库，无外部依赖）：

```bash
# 1. 运行内置合成示例（临时目录）
python -X utf8 -B scripts/history.py --demo

# 2. 初始化账本
python -X utf8 -B scripts/history.py init \
  --ledger <PROJECT_DIR>/experiments/history.jsonl \
  --title "My Research Lineage"

# 3. 追加批次并重渲染 DIRECTIONS.md
python -X utf8 -B scripts/history.py append \
  --ledger <PROJECT_DIR>/experiments/history.jsonl \
  --batch <PROJECT_DIR>/experiments/batch_001.jsonl \
  --project <PROJECT_DIR>

# 4. 校验账本与 DIRECTIONS.md 是否同步
python -X utf8 -B scripts/history.py check \
  --ledger <PROJECT_DIR>/experiments/history.jsonl \
  --project <PROJECT_DIR>

# 5. 查询指定方向/口径/指标及父子差值
python -X utf8 -B scripts/history.py query \
  --ledger <PROJECT_DIR>/experiments/history.jsonl \
  --scope local --metric f1
```
