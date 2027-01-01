---
name: anndata-ops
description: 结构化操作 AnnData（.h5ad 与 Zarr）对象：低内存 backed 流式切片、layers/obsm/varm/uns 契约检查、稀疏矩阵卫生管理与跨数据集基因轴对齐。
license: MIT
metadata:
  origin: curated-open
  inspired_by: "scverse/anndata & K-Dense-AI/scientific-agent-skills"
  version: "1.0.0"
  tags:
    - anndata
    - h5ad
    - zarr
    - single-cell
---

# AnnData 结构操作与流式卫生

围绕 `.h5ad` 与 Zarr 格式提供低内存切片、字段契约、稀疏矩阵维护和跨数据集基因轴对齐的标准化操作流程。

## 何时用 / 何时不用

**适用：**
- 读取、检查、拆分或合并 `.h5ad` / `.zarr` 单细胞或多组学矩阵。
- 内存受限环境下需要 `backed="r"` 分块统计、只读抽样或流式导出。
- 对齐多个数据集的 `var_names` 基因轴、核查 `layers` 与 `obsm` 维度契约。

**不适用：**
- 只需离线交互式浏览已有矩阵分布与散点图（改用 `h5ad-web-explorer`）。
- 执行完整 QC 过滤、归一化、降维聚类流程（改用 `scanpy-qc-workflow`）。
- 非矩阵型的通用表格目录盘点（改用 `dataset-profiler-catalog`）。

## 操作步骤

1. **先只读探测结构，禁止整表载入**
   - 用 `anndata.read_h5ad("<DATA_DIR>/sample.h5ad", backed="r")` 检查 `n_obs`、`n_vars`、`obs.columns`、`var.columns`、`layers.keys()`、`obsm.keys()`、`uns.keys()`。
   - 若环境无 `anndata`，直接用 `h5py.File(..., "r")` 检查 `/X` 存储类型（CSR/CSC/dense）和 `encoding-type` 属性。
2. **核查对象契约与索引唯一性**
   - 确认 `adata.obs_names.is_unique` 与 `adata.var_names.is_unique`；出现重复先调用 `obs_names_make_unique()` / `var_names_make_unique()` 并记录重命名映射，不得静默覆盖。
   - 检查 `layers["counts"]` 是否保存原始整数计数；确认 `X` 的量纲（raw counts / log1p / z-score）并在 `uns["scale"]` 写入明确声明。
   - 校验 `obsm` 行数等于 `n_obs`，`varm` 行数等于 `n_vars`，`obsp`/`varp` 为匹配方阵。
3. **执行稀疏矩阵卫生管理**
   - 按访问模式选择存储格式：按细胞切片与流式统计用 `scipy.sparse.csr_matrix`；按基因切片用 `csc_matrix`。
   - 大矩阵严禁对全局调用 `.toarray()` 或 `.todense()`；分块（如 `chunk_size=2048`）计算统计量。
   - 过滤后执行 `X.eliminate_zeros()` 清理显式零值，并统一 `float32`/`int32` 避免磁盘膨胀与隐式 `float64` 拷贝。
4. **分块切片与安全落盘**
   - `backed="r"` 下切片返回视图时，仅对目标小块调用 `.to_memory()`；修改后写出新文件 `<OUT_DIR>/subset.h5ad`，避免覆盖原始归档。
   - 跨节点共享或增量追加时优先使用 Zarr（`write_zarr`），启用压缩并固定 `chunks` 形状匹配主要读取轴。
5. **跨数据集基因轴对齐**
   - 先统一基因命名空间（如 Ensembl ID 或标准 Symbol），保留原名列 `var["orig_symbol"]` 和版本号。
   - 合并前明确选择 `join="inner"`（交集）或 `join="outer"`（并集）。
   - 使用 `outer` 并集时必须同时保存布尔掩码（如 `measured_mask` 或 `obs["panel_present"]`），**严禁把未测基因静默填 0 当作真实零表达**。

## 输出格式与硬边界

- **标准输出清单**：输入/输出路径、SHA-256 或文件大小、`shape (n_obs, n_vars)`、`X` 稀疏类型与 dtype、`layers/obsm/varm` 键列表、重复索引处理计数、基因轴交集/并集与缺失比例。
- **硬边界**：
  - 禁止修改原始只读 `.h5ad` 归档；所有转换输出写到新路径。
  - 禁止在 `adata.X` 中混入 `NaN`/`Inf` 却未在报告中标注计数。
  - 禁止跳过 `categories`/`codes` 编码核查，导致跨版本 `h5py` 读取时把整型编码误作数值特征。
  - 禁止把不同批次、不同基因面板直接 `concat(..., fill_value=0)` 而不附带观测掩码。
