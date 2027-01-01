# analysis/ — 问题分析与质询

失败根因分诊、红队审计、第一性原理、统计假设检验、审稿与数学推导

```text
analysis/
├── failure-and-bottleneck-triage    [自研]            分诊未启动/阻塞/测量伪影/bug/欠拟合/真阴性与最小对照
├── first-principles                 [外部精选]          第一性原理拆解：质疑前提、剥离类比、隔离硬约束并重构方案
├── kill-argument                    [存量收编]          定向攻击核心论点，寻找致命反驳与脆弱前提
├── math-research                    [存量收编] +scripts 复杂数学命题证明发现、修复、反例构造与简化
├── math-research-activator          [存量收编]          从数学原理、证明思路与反例启发新 AI 算子与架构
├── ml-math                          [存量收编] +scripts ML 公式推导、梯度/损失审计与公式-代码对齐检查
├── paper-claim-audit                [存量收编]          逐条核验论文主张与实验表格、图表证据是否闭环
├── peer-review                      [外部精选]          按顶刊标准核查主张-证据一致、方法统计与可复现缺陷
├── red-team-audit                   [自研]            结论红队打假：抓整包差冒充单组件因果、时间线倒推与偷换口径
├── scientific-critical-thinking     [外部精选]          筛查混杂偏倚、伪重复、选择偏差与过度因果外推
├── statistical-analysis             [外部精选] +scripts 假设检验前提核查、效应量、bootstrap CI 与多重检验校正
└── sympy                            [存量收编]          SymPy 精确符号计算、方程求解与 LaTeX/代码转换
```

## 按需安装

```bash
python scripts/install.py --module analysis --target <your-project>/.agents/skills
# 或单装一个 Skill：
python scripts/install.py --skill failure-and-bottleneck-triage --target <your-project>/.agents/skills
```
