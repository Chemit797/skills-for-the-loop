---
name: workspace-lint-auditor
description: 对任意科研工作区执行只读审计，检查 Markdown frontmatter 重复 ID、失效相对链接、超大文件、受保护文件 SHA-256 摘要不匹配及缺失必填元数据字段。
metadata:
  origin: self-built
  version: "1.0.0"
  tags:
    - lint
    - audit
    - integrity
    - markdown
---

# 工作区只读审计器

在不修改任何文件的前提下，一次扫描科研工作区的 5 类常见结构与完整性缺陷并给出可机读报告。

## 何时用 / 何时不用

- 用：交接前、归档前、合入文档批处理后或 CI 门禁中核对工作区一致性时。
- 用：怀疑存在重复记录 ID、断链、误提交大文件或受保护文件被改动时。
- 不用：需要自动批量改写链接或自动删除文件（本脚本严格只读）。
- 不用：检查 `AGENTS.md` / `RUNBOOK.md` 行数膨胀与动态状态混入（使用 `doc-and-context-trimmer`）。
- 不用：校验实验指标差值或 JSONL 账本同步（使用 `experiment-lineage`）。

## 操作步骤

1. 按工作区规模设定参数：
   - `--max-file-mb`：超大文件阈值（默认 `50` MB）。
   - `--required-fields`：frontmatter 必填字段（默认 `id,title`，可改为 `id,title,date,owner` 等）。
   - `--meta-dirs`：可选逗号分隔目录列表，强制其中所有 `.md` 都必须包含 YAML frontmatter。
   - `--manifest`：可选 JSON 文件（格式 `{"files": [{"path": "...", "sha256": "...", "bytes": 123}]}`），逐字节核对受保护文件摘要与字节数。
   - `--exclude`：在默认跳过目录（`.git`、`__pycache__`、`.venv` 等）之外额外排除的目录名。
2. 运行只读扫描，建议同时在自动化门禁中使用 `--json`。
3. 逐类处理报告输出：
   - `duplicate_ids`：保留唯一权威 ID，旧副本改名或归档并留痕。
   - `broken_links`：修复相对路径，或移除越界/绝对本机路径引用。
   - `oversized_files`：移出 Git 跟踪并核对 `.gitignore` 规则。
   - `digest_mismatches`：立即核对变更来源与授权；未经核准不得更新基准清单。
   - `missing_metadata`：补齐 frontmatter 字段或把非记录文档移出 `--meta-dirs`。
4. 修复后重跑审计直到退出码为 `0`（`issue_count == 0`）。

## 输出格式与硬边界

- **五项固定检查**：`duplicate_ids`（忽略大小写）、`broken_links`（跳过代码块/行内代码/外部 URL/纯锚点，检测越界与绝对路径）、`oversized_files`、`digest_mismatches`、`missing_metadata`。
- **严格只读与路径防护**：绝不写入被扫描目录；校验 manifest 时拒绝绝对路径、`..` 穿越、反斜杠路径及符号链接/重解析点。
- **退出码契约**：无问题返回 `0`；存在任意发现或参数/清单非法返回非 `0`。
- **忽略规则**：默认跳过 `.git`、`__pycache__`、`node_modules`、`.venv`、`venv`、`.mypy_cache`、`.pytest_cache`、`.ruff_cache`。

## 随附脚本

`scripts/lint_workspace.py`（纯 Python 3.10+ 标准库）：

```bash
# 1. 运行内置示例，验证全部 5 类检测器
python -X utf8 -B scripts/lint_workspace.py --demo

# 2. 扫描工作区并输出 Markdown 摘要
python -X utf8 -B scripts/lint_workspace.py --root <PROJECT_DIR>

# 3. 启用必填元数据目录与受保护文件 SHA-256 清单（JSON 输出）
python -X utf8 -B scripts/lint_workspace.py \
  --root <PROJECT_DIR> \
  --max-file-mb 25 \
  --required-fields id,title,date,owner \
  --meta-dirs notes,docs/solutions \
  --manifest <PROJECT_DIR>/protected_manifest.json \
  --json
```
