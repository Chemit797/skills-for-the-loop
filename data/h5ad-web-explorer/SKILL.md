---
name: h5ad-web-explorer
description: 低内存流式扫描 .h5ad、.npz、.csv 矩阵并生成单文件零依赖离线交互式 HTML 浏览器，支持 2D obsm 散点着色、obs/var 分布、基因搜索、Panel 缺失基因检查与批次计数表。
metadata:
  origin: self-built
  version: "1.0.0"
  tags:
    - h5ad
    - single-cell
    - html-explorer
    - profiling
---

# 单细胞矩阵离线交互浏览器（h5ad-web-explorer）

流式解析 `.h5ad`（优先 `h5py` 或 `anndata` backed 模式）、`.npz`、`.csv`/`.tsv` 或纯标准库 `--demo` 合成矩阵，输出零 CDN 单文件交互式 `HTML` 浏览页。

## 何时用 / 何时不用

**适用：**
- 快速验看新入库单细胞或空间转录组 `.h5ad` 的维度、稀疏度、批次均衡与嵌入形态。
- 无 Web 后端、无外网或仅凭本地浏览器 `file://` 打开分享静态单文件检查页。
- 对照参考基因面板（`--panel`）核查覆盖率、大小写差异与缺失基因清单。

**不适用：**
- 需要执行过滤、归一化、HVG 或 pseudobulk 写入新矩阵（改用 `scanpy-qc-workflow` 或 `anndata-ops`）。
- 仅需跨目录表格数据字典与 SHA-256 盘点（改用 `dataset-profiler-catalog`）。
- 做训练/测试集泄漏审计或预测基线校验（改用 `leakage-and-split-auditor` / `measurement-sanity-check`）。

## 操作步骤

1. **确认输入格式与可选面板清单**
   - `.h5ad` 自动优先使用 `h5py` 分块流式读取（CSR 按行块、CSC 按列块、dense 按行块），未装 `h5py` 时自动回退 `anndata` 的 `backed="r"` 模式。
   - 无 HDF5 依赖时支持 `.npz`（需 `numpy`）或 `.csv`/`.tsv`（细胞为行、基因为列，纯标准库双遍流式扫描），也可传入 `--obs-csv <OBS_META_CSV>` 补充注释与坐标。
   - 如需核查面板覆盖率，准备 `.txt`（每行一个基因）、`.csv`/`.tsv` 或 `.json` 面板文件并传入 `--panel`。
2. **执行流式统计与 HTML 生成**
   - 设定合理采样上限 `--max-points`（默认 `8000`）与着色基因上限 `--max-genes-color`（默认 `40`），避免单文件 HTML 体积过大。
   - 如需同时存档结构化摘要指标供后续看板引用，追加 `--json-out <SUMMARY_JSON>`。
3. **打开离线页面逐项核查**
   - **顶部 KPI 条**：确认 `n_obs`、`n_vars`、全局稀疏度、每细胞中位计数/基因数及 Panel 覆盖率。
   - **2D 嵌入散点**：在 `X_umap`/`spatial` 等坐标间切换，按 `obs` 分类/数值列或 `gene:<SYMBOL>` 着色；点击图例可筛选高亮特定类别，悬停查看坐标与批次。
   - **obs 与 var 分布**：核对类别偏斜、数值长尾、基因检出率与细胞稀疏度直方图。
   - **基因搜索与 Panel 缺失检查**：搜索特定基因并点击可着色行联动散点图；筛选或一键复制缺失面板基因清单，核查是否存在大小写不匹配。
   - **批次计数表**：按细胞数、占比、平均检出基因数和总计数排序，识别异常小批或低深度批次。

## 输出格式与硬边界

- **输出产物**：单文件自包含 HTML（内联 CSS/JS/Canvas/SVG，零 CDN、零外链请求）及可选紧凑 JSON 摘要。
- **硬边界**：
  - 严格只读输入矩阵，不回写原 `.h5ad` / `.npz` / `.csv`。
  - 禁止将全量大型稀疏矩阵一次性 `.toarray()` 载入内存；所有统计必须走分块流式累加。
  - 仅在采样细胞（`<= --max-points`）上保存少量高变/指定基因表达向量用于散点着色；基因表与直方图仍基于全量细胞统计。
  - 页面不代表正式 QC、批次整合或比赛评估通过；若输入缺 `obsm`，散点面板明确提示空状态而非伪造坐标。

## 随附脚本

- `scripts/build_h5ad_viewer.py`：支持 `--input`（`.h5ad`/`.npz`/`.csv`/`.tsv`）或纯标准库 `--demo`。

```bash
# 1) 零依赖合成示例（无需 h5py/anndata/numpy）
python scripts/build_h5ad_viewer.py --demo -o <OUT_DIR>/demo_explorer.html

# 2) 流式解析 .h5ad 并核查参考面板与指定基因
python scripts/build_h5ad_viewer.py \
  --input <DATA_DIR>/dataset.h5ad \
  --panel <DATA_DIR>/panel_genes.txt \
  --genes MARKER_A,MARKER_B \
  --embedding X_umap \
  --color-col cell_type \
  --batch-col batch \
  --max-points 8000 \
  --chunk-size 2048 \
  --json-out <OUT_DIR>/summary.json \
  -o <OUT_DIR>/explorer.html

# 3) 解析纯 CSV 表达矩阵 + 细胞元数据
python scripts/build_h5ad_viewer.py \
  --input <DATA_DIR>/expr_cells_by_genes.csv \
  --obs-csv <DATA_DIR>/obs_meta.csv \
  -o <OUT_DIR>/csv_explorer.html
```
