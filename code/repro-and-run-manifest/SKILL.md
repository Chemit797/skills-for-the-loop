---
name: repro-and-run-manifest
description: 为每次实验运行生成绑定代码树 SHA-256、同名脚本相对路径、Git 状态、配置与种子、Python 环境及输入输出摘要的清单，并提供 verify 子命令检测运行后漂移。
metadata:
  origin: self-built
  version: "1.0.0"
  tags:
    - reproducibility
    - manifest
    - sha256
    - drift-detection
---

# 可复现运行清单与漂移校验

将每次实验产出的文件严格绑定到当时的代码树、配置、环境与输入输出摘要，并在交接或复核时检测任何事后改动。

## 何时用 / 何时不用

- **何时用**
  - 关键基线、消融实验或候选产出需要在跨会话、跨机器间核验复现来源。
  - 仓库存在多个同名脚本（如不同子目录下的 `train.py`），需要消除路径歧义。
  - 审计、复盘或打包前需要确认代码/输入/输出自上次运行以来未被意外修改。
- **何时不用**
  - 一次性的临时探索且不进入任何结论、报告或候选列表。
  - 仅用于检查远端作业是否仍在运行（改用 `long-job-recovery`）。

## 操作步骤

1. **在运行前后固定范围**：明确 `<CODE_DIR>`、配置文件、随机种子 `<SEED>`、输入 `<DATA_DIR>` 与输出 `<OUTPUT_DIR>`，确保每次运行使用唯一 `--run-id`。
2. **生成运行清单**：运行 `make_run_manifest.py create`，对代码树按标准化 POSIX 相对路径逐文件计算 SHA-256，同时记录 `git` commit/分支/脏改动摘要、Python 版本与输入输出摘要。
3. **保留独立元字段**：用 `--meta key=value` 记录决策范围或授权编号等非敏感上下文；不要把科学结论、工程校验与提交许可混为单一“通过”字段。
4. **交接与复核前校验**：运行 `make_run_manifest.py verify --manifest <MANIFEST_JSON>`，核对代码树、配置、输入、输出和 Git commit 是否发生漂移。
5. **处理漂移结果**：若返回 `DRIFT`（退出码 `1`），先逐项排查 `code_modified`、`code_added`、`code_deleted`、`input_drift`、`output_drift`，禁止覆盖原清单掩盖变更，应追加新 `--run-id` 清单记录。

## 输出格式与硬边界

- **核心清单字段**：`schema_version`、`run_id`、`created_at_utc`、`code_tree_sha256`、`code_files`（相对路径 -> `sha256`、`size_bytes`）、`git`、`environment`、`seed`、`command`、`configs`、`inputs`、`outputs`、`meta`。
- **硬边界**
  - 所有代码文件键均为相对 `<CODE_DIR>` 的 POSIX 路径（如 `pkg_a/run.py` 与 `pkg_b/run.py` 各自独立散列），杜绝同名覆盖。
  - 默认不写入本机绝对用户路径，仅记录相对路径、主机架构与 Python 实现/版本。
  - 本清单**只证明字节一致与来源绑定**，不自动证明模型可重复得出相同数值（如非确定性 GPU 算子）或科学指标成立。
  - 非 Git 仓库同样可用：`git.in_git_repo=false`，校验仍以 SHA-256 为准。

## 随附脚本

```bash
# 生成运行清单
python -X utf8 -B scripts/make_run_manifest.py create \
  --run-id exp_001 \
  --code-dir <PROJECT_DIR>/src \
  --config <PROJECT_DIR>/config.yaml \
  --seed 42 \
  --command "<MODEL_CMD>" \
  --input <DATA_DIR>/train.csv \
  --output <OUTPUT_DIR>/preds.csv \
  --packages numpy,pandas \
  --manifest-out <OUTPUT_DIR>/run_manifest.json

# 校验运行后是否漂移
python -X utf8 -B scripts/make_run_manifest.py verify \
  --manifest <OUTPUT_DIR>/run_manifest.json \
  --code-dir <PROJECT_DIR>/src \
  --base-dir <PROJECT_DIR>

# 运行内置演示（展示 MATCH -> 同名脚本修改 -> DRIFT 检出）
python -X utf8 -B scripts/make_run_manifest.py --demo
```

### 常用参数

- `create --all-files`：散列代码目录下全部非忽略文件（默认仅散列常见代码与配置扩展名）。
- `create --exclude-dirs`：逗号分隔忽略目录（默认 `.git,__pycache__,.venv,venv,node_modules,.pytest_cache,.mypy_cache,dist,build`）。
- `verify --skip-git / --skip-inputs / --skip-outputs / --skip-code`：按需跳过某类校验（会记录为 `skipped` 而非 `MATCH`）。
- `--demo`：在临时目录构造同名脚本，验证清单创建与精确漂移检出。

### 退出码

- `0`：创建成功、`verify` 结果为 `MATCH`，或 `--demo` 自检通过。
- `1`：`verify` 检测到漂移（`DRIFT`）。
- `2`：清单缺失、JSON 无效或参数错误。
