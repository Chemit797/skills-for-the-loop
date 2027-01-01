---
name: hypothesis-generation
description: Formulate falsifiable, pre-registered hypotheses with competing explanations, observable predictions, positive and negative controls, pre-committed kill-switches, and explicit separation of exploratory versus confirmatory runs to prevent HARKing.
license: MIT
metadata:
  origin: curated-open
  inspired_by: K-Dense-AI/scientific-agent-skills
  version: "1.0"
  tags:
    - hypothesis
    - pre-registration
    - anti-harking
    - experimental-controls
---

# 假设生成与预注册

在消耗算力或看到结果前，写出可证伪的竞争假设、对照、观测预测与停机线，严格隔离探索与确认以杜绝 HARKing。

## 何时用 / 何时不用

- **何时用**：立项新实验、设计关键机制消融、决定是否投入高成本训练，或需要将模糊灵感转成可判真伪的实验卡。
- **何时用**：已有现象反常但存在多个竞争解释，需要提前锁定判据。
- **何时不用**：实验已经失败且需定位根因层级（改用 `failure-and-bottleneck-triage`）。
- **何时不用**：实验已完成且需校验统计量与多重校正（改用 `statistical-analysis`）。

## 操作步骤

1. **锁定待解释现象与决策关联**
   - 写清当前父项基线、观测缺口或目标提升。
   - 回答：*「如果这个假设为真 vs 为假，下一笔预算动作会有什么不同？」* 若动作相同，直接跳过假设包装，先做最低成本基线。

2. **撰写至少一对竞争假设（H1 vs H0/H2）**
   - **H1（目标机制）**：具体到变量、作用路径、受影响子群及预期方向/量级（禁止写成「可能会提升效果」）。
   - **H0（零假设）**：机制无实质效应（增益落入噪音或最小有意义效应量 SESOI 以内）。
   - **H2（替代机制）**：至少写出 1 个最可能偷走功劳的非目标解释（如容量/范数变化、正则效应、数据分布偶然）。

3. **预注册可观测量与判别预测**
   - 在运行前冻结：评估集合、主指标、方向、次级安全指标（不得回退的子集/最差组）、独立统计单元与多重检验族大小 `m`。
   - 对 H1、H0、H2 分别写明「应当看到什么数值/模式」和「绝对不应看到什么」。

4. **配齐阳性对照与阴性对照**
   - **阳性对照（Positive control）**：已知应当成功的极简场景或已知强锚点，用于证实流程和评分器没有失灵。
   - **阴性对照 / 匹配对照（Negative / matched control）**：去除目标机制但保留范数、算力、参数量或随机扰动结构，用于防止把副效应误认成机制收益。

5. **预承诺停机线与证伪条件（Kill-switches）**
   - 写定明确数字：提前中止线（如预算/步数耗尽仍低于阈值）、回退否决线（安全指标下跌超过容忍值）、以及「结果证伪时不再继续调参救活」的上限次数。

6. **打标探索性 vs 确认性（Anti-HARKing）**
   - **Exploratory（探索性）**：允许发现意外现象、提出新假设、调整指标；产出**只能**作为下一轮候选假设，绝不能作为最终确认结论。
   - **Confirmatory（确认性）**：冻结假设卡、摘要哈希与评估集；运行期间禁止改主指标、删难例或扩搜；意外发现须单开新卡重验。

## 输出格式与硬边界

输出一份可归档的预注册假设卡：

```markdown
### 假设卡：<HYP_ID> | 模式：Exploratory / Confirmatory
- **登记时间 / 冻结版本**：<TIMESTAMP / CONFIG_OR_COMMIT_ID>
- **父项与决定问题**：<父项>；结果将决定 <动作 A> 还是 <动作 B>
- **H1（目标）**：<机制 + 受影响样本 + 预期方向/SESOI>
- **H0（零）** / **H2（替代解释）**：<...>
- **冻结评估口径**：数据集=<...> | 主指标=<...> | 安全指标=<...> | 统计单元=<...> | 族大小 m=<...>
- **对照设计**：阳性对照=<...> | 阴性/匹配对照=<...>
- **判定与 Kill-switch**：
  - 支持 H1：<量化条件>
  - 证伪/终止：<量化条件 + 停止后续投入>
  - 无法判别：<处理方式>
```

硬边界：
- **禁止 HARKing**：看到结果后才改写的假设必须标为 `Exploratory (post-hoc)`，禁止冒充事前预注册。
- **禁止**设计「无论结果如何都能圆回来」的不可证伪假设。
- **禁止**在同一张确认性卡片上事后更换主指标或隐瞒未通过的安全子指标。
- **禁止**省略匹配/阴性对照，仅用弱基线赢分来宣称新机制成立。
