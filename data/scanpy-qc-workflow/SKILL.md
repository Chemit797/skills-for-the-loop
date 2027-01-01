---
name: scanpy-qc-workflow
description: 单细胞 RNA-seq 标准化 QC 与预处理流程：线粒体/核糖体/UMI/基因数过滤、双细胞与环境 RNA 预防、原始层保留与归一化、HVG、PCA/UMAP/Leiden 及去伪重复 pseudobulk 聚合。
license: MIT
metadata:
  origin: curated-open
  inspired_by: "scverse/scanpy & K-Dense-AI/scientific-agent-skills"
  version: "1.0.0"
  tags:
    - scanpy
    - scrna-seq
    - qc
    - pseudobulk
---

# 单细胞 RNA-seq QC 与预处理工作流

从原始计数 `.h5ad` 出发完成质量过滤、归一化、高变基因选择、降维聚类与样本级 pseudobulk 聚合，避免伪重复与原始计数丢失。

## 何时用 / 何时不用

**适用：**
- 新入库单细胞转录组计数矩阵的质量控制与预处理。
- 构建 PCA/UMAP/Leiden 探索图谱前统一过滤、归一化与 HVG 基准。
- 下游差异表达、跨数据集对比或建模前需要将细胞聚合成供体/样本级 pseudobulk。

**不适用：**
- 矩阵已是 z-score、缩放后响应值或蛋白/表观模态且无原始 UMI 计数。
- 仅需查看文件结构和字段契约（改用 `anndata-ops`）或生成离线浏览页（改用 `h5ad-web-explorer`）。
- 划分训练/测试集与检查跨批泄漏（改用 `leakage-and-split-auditor`）。

## 操作步骤

1. **校验原始计数并备份 `layers["counts"]`**
   - 确认输入 `X` 为非负整数原始计数（检查小数比例、负数与最大值）；先执行 `adata.layers["counts"] = adata.X.copy()`。
   - 在 `var` 中按物种命名规范标记 `mt`（线粒体）、`ribo`（核糖体）、`hb`（血红蛋白）布尔列，并调用 `sc.pp.calculate_qc_metrics(adata, qc_vars=["mt", "ribo", "hb"], inplace=True)`。
2. **按样本分层设定 QC 阈值**
   - 检查每批 `total_counts`、`n_genes_by_counts`、`pct_counts_mt` 分布，优先使用中位数绝对偏差（MAD，常见 `3–5 * MAD`）而非跨批次一刀切固定阈值。
   - 同时保留过滤前与过滤后每批次细胞数及损失比例；若某批损失异常偏高，先排查组织状态（如高线粒体代谢细胞）再决定是否放宽阈值。
3. **双细胞与环境 RNA 预防**
   - 按独立文库/样本运行双细胞检测（如 Scrublet），仅打分标记 `doublet_score` 与 `predicted_doublet`；不要盲删处于过渡态或高增殖期的真实细胞群。
   - 若存在空液滴背景或高丰度血红蛋白/分泌基因污染，先记录环境 RNA 校正工具与版本，并保留未校正 `layers["counts"]` 便于对照复核。
4. **归一化与 HVG 选择**
   - 在工作拷贝上运行 `sc.pp.normalize_total(adata, target_sum=1e4)` 与 `sc.pp.log1p(adata)`，并将结果另存为 `layers["log1p_norm"]`。
   - 选择高变基因：若用 `flavor="seurat_v3"`，**必须**指定 `layer="counts"` 且在原始整数计数上计算；若用 `flavor="seurat"`，使用 log1p 归一化矩阵。跨批次时传入 `batch_key` 减少纯批次驱动基因。
5. **降维与聚类（可复现）**
   - `sc.pp.pca(adata, n_comps=50, mask_var="highly_variable", random_state=42)`，检查方差解释曲线确定主成分数。
   - `sc.pp.neighbors(adata, n_pcs=30, random_state=42)`、`sc.tl.umap(adata, random_state=42)`、`sc.tl.leiden(adata, resolution=0.8, random_state=42)`。
   - 若不同批次在 UMAP 上完全分离，记录为批次效应诊断结果；下游整合前保留未整合基线图用于核对是否过度校正。
6. **Pseudobulk 聚合避免伪重复**
   - 做组间差异分析、模型评估或跨研究排序时，按独立生物样本（`donor`/`sample_id` × `cell_type`）对 `layers["counts"]` **求和**（非细胞级均值混算），再对样本级矩阵执行库大小归一化或统计检验。
   - 过滤细胞数过少的伪样本（如 `n_cells < 20`），并在结果表中明确写出样本数 `n_samples` 而非细胞数 `n_cells`。

## 输出格式与硬边界

- **标准输出清单**：过滤前后 `(n_obs, n_vars)` 与分批损失表、QC 阈值与计算方式（固定或 MAD）、双细胞标记数、`layers` 列表（必含 `counts`）、HVG 方法与 `batch_key`、PCA/UMAP/Leiden 参数与随机种子、pseudobulk 维度与分母说明。
- **硬边界**：
  - 禁止在覆盖 `X` 为 `log1p` 或 `scale` 后丢失原始计数层 `layers["counts"]`。
  - 禁止把细胞级 p 值当成供体/实验级独立重复显著性结论（严禁忽略伪重复）。
  - 禁止对已 `scale` 含负值的矩阵再次运行 `normalize_total`、`log1p` 或 `seurat_v3`。
  - 禁止在不记录参数与过滤前细胞数的情况下直接丢弃整批低检出样本。
