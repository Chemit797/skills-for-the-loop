# evaluation/ — 评估校准与复盘

官方指标对拍、闭卷真值库切分、隔离推理盖章、噪声校准、配对切片分解与复盘

```text
evaluation/
├── evaluator-noise-calibrator       [自研]   +scripts 测多随机种子噪声底线，校准筛错/头部排序/增量 MAE（A-D 分级）
├── isolated-eval-runner             [自研]   +scripts public_blind 闭卷推理、访问审计盖章 GREEN/RED 与接口文档生成
├── leaderboard-score-reconciler     [自研]   +scripts 从原始快照重算未舍入分差、并列排名与多板加权总分
├── leakfree-vault-splitter          [自研]   +scripts 按实体/研究血缘切分 Dev/OOD/Locked 真值库与 12 项隔离审计
├── official-metric-parity           [自研]   +scripts 1:1 复刻官方指标，跑手算样例、锚点与无定义边界测试
├── paired-slice-decomposer          [自研]   +scripts 配对四象限「救回/丢失/共命中升降」分解、表达式切片与最差组报警
└── project-retrospective            [自研]            隔离事后视角对照事前决策，按事实/解释/建议提炼带反例复盘
```

## 按需安装

```bash
python scripts/install.py --module evaluation --target <your-project>/.agents/skills
# 或单装一个 Skill：
python scripts/install.py --skill evaluator-noise-calibrator --target <your-project>/.agents/skills
```
