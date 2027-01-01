---
name: project-board-generator
description: 通用离线 HTML 项目看板生成器：扫描任意项目目录中的 Markdown frontmatter 笔记与 JSON 记录，生成单文件零依赖交互式 board.html，支持轮次/状态筛选、refs 跳转、反向引用与缺字段挂起标记。
metadata:
  origin: self-built
  version: "1.0.0"
  tags:
    - dashboard
    - project-board
    - offline-html
    - markdown
---

# 通用离线项目看板生成器（project-board-generator）

扫描任意 `<PROJECT_DIR>` 中的 Markdown YAML frontmatter（`id/round/status/owner/date/title/refs`）与 JSON 记录，生成单文件零外链交互式 `board.html`。

## 何时用 / 何时不用

**适用：**
- 研究、工程或竞赛项目需要用纯文件（Markdown + JSON）沉淀轮次记录并一键汇总离线看板。
- 无需启动 Web 服务或部署数据库，直接在本地浏览器 `file://` 打开检索与筛选进展。
- 需要自动标记缺失必填字段、重复 ID、非法日期或悬空引用（`refs` 断链）的挂起记录。

**不适用：**
- 绘制评估排名倒挂散点、差值热图或消融瀑布图（改用 `eval-diagnostic-plots`）。
- 浏览单细胞表达矩阵与 2D 嵌入散点（改用 `h5ad-web-explorer`）。
- 做原始数据集文件 SHA-256 盘点与字段字典（改用 `dataset-profiler-catalog`）。

## 操作步骤

1. **约定最小记录头字段**
   - Markdown 笔记顶部使用 `---` 包裹 YAML frontmatter；默认必填字段为 `id,round,status,owner,date,title`，可选 `refs`（支持行内列表 `[A, B]`、多行 `- A` 或逗号/空格分隔）。
   - JSON 记录支持单对象、对象数组，或包含 `records`/`items`/`entries`/`tasks` 键的对象；无需特定固定文件名。
2. **运行生成器构建离线看板**
   - 如需自定义必填项，通过 `--required-fields` 传入逗号分隔列表；缺任意必填项、日期格式非法或 `id` 重复均会自动置为 `on_hold=true`。
   - 默认跳过无 frontmatter 的普通说明文档；若希望将其一并列入待补齐挂起清单，附加 `--include-plain-md`。
   - 如需导出解析后索引给其他脚本消费，附加 `--json-out <BOARD_JSON>`。
3. **打开 `board.html` 核查状态与引用链**
   - 使用顶部关键词搜索、`round`/`status`/`owner` 下拉筛选与“仅看挂起”开关快速定位待处理记录。
   - 在“列表视图”与“状态看板”间切换；点击记录查看右侧详情（正文预览、扩展字段、挂起原因、反向引用 `backlinks`）。
   - 点击蓝色 `refs` 芯片直接跳转目标记录；红色带 `!` 标签表示断链引用，需补齐目标记录或修正编号。

## 输出格式与硬边界

- **输出产物**：单文件自包含 `board.html`（内联 CSS/JS，零 CDN、零后端）及可选 `--json-out` 结构化索引。
- **硬边界**：
  - 对 `<PROJECT_DIR>` 严格只读，不自动补写或改写源 Markdown/JSON 文件。
  - 看板不绑定任何固定目录名、成员名单或特定项目配置文件；所有项目均通过命令行参数传入。
  - 无 frontmatter 且未传 `--include-plain-md` 的 Markdown 会计入 `skipped_files`，避免把普通 README 误标为挂起任务。
  - 断链引用会标红并记入 `n_broken_refs`，不会静默忽略。

## 随附脚本

- `scripts/build_board.py`：纯标准库零依赖实现，支持 `--demo` 自检。

```bash
# 1) 临时目录合成演示（含正常记录、JSON 记录、断链引用与缺字段挂起项）
python scripts/build_board.py --demo -o <OUT_DIR>/demo_board.html

# 2) 扫描任意项目目录生成看板与 JSON 索引
python scripts/build_board.py \
  --input <PROJECT_DIR> \
  --title "Research Loop Board" \
  --required-fields id,round,status,owner,date,title \
  --max-depth 6 \
  --json-out <OUT_DIR>/board_index.json \
  -o <OUT_DIR>/board.html

# 3) 仅扫描 Markdown 记录（忽略 JSON），且把无 frontmatter 文档标为挂起
python scripts/build_board.py \
  --input <PROJECT_DIR> \
  --no-json \
  --include-plain-md \
  -o <OUT_DIR>/md_board.html
```
