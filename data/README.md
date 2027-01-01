# data/ — 数据治理与探查

H5AD 交互网页探查、数据盘点、血缘防泄漏审计、测量体检与单细胞预处理

```text
data/
├── anndata-ops                      [外部精选]          AnnData (.h5ad/Zarr) 读写、backed 模式与基因轴对齐规范
├── dataset-profiler-catalog         [自研]   +scripts 盘点目录与表格，生成字段字典、SHA-256 清单与别名消歧
├── h5ad-web-explorer                [自研]   +scripts 流式读取 .h5ad/.npz/.csv，生成零后端单文件交互探查网页
├── leakage-and-split-auditor        [自研]   +scripts 审计训练/验证切分的实体重叠、派生泄漏与双向配对伪重复
├── measurement-sanity-check         [自研]   +scripts 开训前体检单位/尺度/掩码，跑零效应、打乱与均值基线
└── scanpy-qc-workflow               [外部精选]          单细胞 QC、归一化、HVG、PCA/UMAP 与去伪重复 pseudobulk
```

## 按需安装

```bash
python scripts/install.py --module data --target <your-project>/.agents/skills
# 或单装一个 Skill：
python scripts/install.py --skill anndata-ops --target <your-project>/.agents/skills
```
