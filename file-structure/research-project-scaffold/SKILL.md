---
name: research-project-scaffold
description: 按 minimal、competition、paper 三种配置快速搭建干净的科研项目目录，生成隔离原始数据/权重/缓存的 .gitignore、不超过 100 行的 AGENTS.md 模板与易变状态分离文件 CURRENT.md。
metadata:
  origin: self-built
  version: "1.0.0"
  tags:
    - scaffold
    - project-structure
    - gitignore
    - agents-md
---

# 科研项目目录脚手架

为新建的机器学习、数据科学、竞赛或论文项目生成标准化目录、数据/日志隔离规则、`AGENTS.md` 与 `CURRENT.md`。

## 何时用 / 何时不用

- 用：新开科研项目、竞赛分支或论文复现仓库，需要从第一天隔离原始数据、权重与易变状态时。
- 用：整理混乱的探索目录前，先在 `--dry-run` 下预览标准布局。
- 不用：已有成熟目录约定且受团队 CI 约束的存量仓库（勿盲目覆盖）。
- 不用：需要审计已有仓库的重复 ID、断链或哈希时（使用 `workspace-lint-auditor`）。
- 不用：只想精简已膨胀的 `AGENTS.md` 或 `RUNBOOK.md` 时（使用 `doc-and-context-trimmer`）。

## 操作步骤

1. 选择目标画像（`--profile`）：
   - `minimal`：`src/`、`configs/`、`data/{raw,processed}/`、`runs/`、`notes/`，适合轻量实验与工具原型。
   - `competition`：在基础布局上拆分 `src/{features,models,eval}/`、`experiments/`、`submissions/{local,official}/`、`handoffs/`、`docs/solutions/`，显式隔离本地与官方记录。
   - `paper`：增加 `experiments/`、`notebooks/`、`figures/`、`tables/`、`paper/{sections,refs}/`、`repro/`、`docs/solutions/`，便于图表与代码溯源。
2. 先执行 `--dry-run` 预览待建目录与模板文件，确认不会误触已有文件。
3. 正式运行脚手架生成结构与 `.gitignore`、`AGENTS.md`、`README.md`、`CURRENT.md`（默认跳过已存在文件；仅在确定覆盖模板时传 `--force`）。
4. 把原始数据放在仓库外 `<DATA_DIR>` 或 `data/raw/`（已写入 `.gitignore`），只向 Git 提交代码、配置、小体积报告与文档。
5. 项目启动后立即把动态进度、当前分数和临时待办写入 `CURRENT.md`，保持 `AGENTS.md` 始终小于 100 行。

## 输出格式与硬边界

- **三套画像均生成**：
  - `.gitignore`：排除 `data/raw/*`、`data/processed/*`（保留 `.gitkeep`）、常见二进制/数组数据格式（`*.h5`、`*.h5ad`、`*.parquet`、`*.npz` 等）、模型权重（`*.pt`、`*.pth`、`*.ckpt`、`*.safetensors` 等）、`runs/*`、追踪器日志与本地 `.env` 密钥。
  - `AGENTS.md`：严格小于 100 行，只写目录边界、硬规则和入口命令。
  - `CURRENT.md`：承接易变运行状态与单一下一步。
  - `README.md`：记录画像类型与放置约定。
- **安全默认**：不删除用户现有文件；未传 `--force` 时不覆盖已有 `AGENTS.md` / `.gitignore` / `README.md` / `CURRENT.md`。
- **零环境绑定**：模板内仅使用占位符（如 `<DATA_DIR>`、`<TEST_CMD>`、`<MODEL_CMD>`），不写死机器路径或团队信息。

## 随附脚本

`scripts/init_project.py`（纯 Python 3.10+ 标准库）：

```bash
# 1. 运行内置示例并自检（临时目录）
python -X utf8 -B scripts/init_project.py --demo --profile competition

# 2. 预览计划创建的目录与文件
python -X utf8 -B scripts/init_project.py \
  --target <PROJECT_DIR> --profile paper --name <PROJECT_NAME> --dry-run

# 3. 正式生成 minimal / competition / paper 项目骨架
python -X utf8 -B scripts/init_project.py \
  --target <PROJECT_DIR> --profile competition --name <PROJECT_NAME>
```
