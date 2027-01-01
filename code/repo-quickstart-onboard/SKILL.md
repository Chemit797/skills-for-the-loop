---
name: repo-quickstart-onboard
description: 快速摸清陌生科研或基线代码仓库的目录结构、CLI/Python 入口点、依赖清单与疑似归档脚本，并给出只读安全审查与最小 smoke test 方案，避免盲目执行未知代码。
metadata:
  origin: self-built
  version: "1.0.0"
  tags:
    - onboarding
    - repo-scan
    - smoke-test
    - engineering-guardrail
---

# 陌生代码仓库快速上手

用静态只读扫描建立仓库地图与入口清单，在执行任何训练或脚本前锁定最小可验证基线。

## 何时用 / 何时不用

- **何时用**
  - 首次接手第三方基线、合作方仓库或历史遗留科研代码。
  - 需要区分正式入口、实验脚本与旧版/备份副本，避免跑错同名脚本。
  - 计划投入大算力前，需要先规划最小 smoke test 路线。
- **何时不用**
  - 已经熟悉且有完整 CI/入口文档的单一小脚本。
  - 需要运行动态性能剖析或执行不可信外部代码时（先做隔离环境审查）。

## 操作步骤

1. **先只读扫描，不直接运行代码**：对 `<PROJECT_DIR>` 运行 `scan_entrypoints.py`，导出 JSON 或 Markdown 摘要；禁止在未审查前执行未知脚本、`Makefile` 目标或安装钩子。
2. **核对清单与运行环境**：检查 `manifests` 中的 `pyproject.toml`、`requirements*.txt`、`environment*.yml`、`Makefile`、`Dockerfile`，确认 Python/依赖版本要求与目标机器是否匹配。
3. **定位权威入口点**：优先查看 `pyproject.toml` 的 scripts、`__main__` 入口和带 `argparse`/`click`/`typer` 的脚本；检查 `duplicate_basenames`，用相对路径区分同名文件。
4. **隔离疑似废弃脚本**：复核 `likely_archive_or_dead` 中命中 `archive/`、`old/`、`bak/` 或日期备份命名的脚本，不要把历史副本误当现行管线。
5. **审查危险副作用标记**：逐条查看 `safety_flags`（如删除目录、`shell=True`、外部下载），确认哪些脚本会改写共享目录或触发网络/算力开销。
6. **设计最小 smoke test**：按 `suggested_smoke_commands` 先跑 `--help` 或最小样本/干跑，验证数据单位、输出路径与退出码；基线跑通前不扩算力或大模型。

## 输出格式与硬边界

- **标准输出字段**：`root_name`、`layout`、`manifests`、`entrypoints`、`makefile_targets`、`duplicate_basenames`、`likely_archive_or_dead`、`safety_flags`、`suggested_readonly_steps`、`suggested_smoke_commands`、`truncated`。
- **硬边界**
  - 扫描器仅使用文件读取与 `ast` 静态解析，**绝不** `import` 或执行目标仓库代码。
  - 默认跳过 `.git`、`__pycache__`、`.venv`、`node_modules`、`dist`、`build` 等噪音目录；若 `truncated=true`，需调高 `--max-files` 或分目录重扫。
  - `likely_archive_or_dead` 是启发式线索，删除或归档前仍需人工核对引用关系。
  - 本技能输出的是仓库事实地图，不代表依赖安全审计或科学指标已通过。

## 随附脚本

```bash
# 扫描目标仓库并输出 JSON
python -X utf8 -B scripts/scan_entrypoints.py <PROJECT_DIR> --format json --output <REPORT_JSON>

# 输出精简 Markdown 摘要（限制深度与文件数）
python -X utf8 -B scripts/scan_entrypoints.py <PROJECT_DIR> --max-depth 3 --max-files 1000 --format markdown

# 运行内置合成仓库演示（写入临时目录并自动清理）
python -X utf8 -B scripts/scan_entrypoints.py --demo
```

### 常用参数

- `--max-depth`：目录遍历最大深度（默认 `4`）。
- `--max-files`：最大扫描文件数，防止超大仓库卡顿（默认 `2000`）。
- `--include-hidden`：包含点号开头的隐藏目录/文件。
- `--format json|markdown`：选择结构化 JSON 或阅读友好摘要。
- `--output <FILE>`：将结果原子写入指定文件。
- `--demo`：生成临时合成仓库验证入口识别、同名文件告警与危险模式标记。

### 退出码

- `0`：扫描完成（含 `--demo` 自检通过）。
- `2`：目标路径不存在或参数无效。
