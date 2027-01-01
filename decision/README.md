# decision/ — 创意构思与决策

假说预注册、苏格拉底追问、事前验尸、消融规划、轮次排期与创新性评估

```text
decision/
├── ablation-planner                 [存量收编]          审稿人视角设计组件/超参/替代方案消融矩阵与优先级
├── creative-thinking-for-research   [存量收编]          用组合创新、类比迁移与约束反转启发新思路
├── dse-loop                         [存量收编]          有界预算下的设计空间探索与收敛循环
├── grill-me                         [外部精选]          开跑前苏格拉底式逐题拷问隐含假设、边界与退路
├── hypothesis-generation            [外部精选]          构建可证伪竞争假说、正负对照与 Anti-HARKing 预注册
├── ideation                         [存量收编]          多角色发散与收敛式长程研究方案构思
├── novelty-assessment               [存量收编]          多轮文献检索与严苛审稿视角评估研究想法创新性
├── pre-mortem                       [外部精选]          Gary Klein 事前验尸：假设失败倒推数据/指标/算力死因
└── quota-and-endgame-planner        [自研]   +scripts 倒排剩余完整实验轮数、配额分配、终盘冻结线与五门授权解耦
```

## 按需安装

```bash
python scripts/install.py --module decision --target <your-project>/.agents/skills
# 或单装一个 Skill：
python scripts/install.py --skill ablation-planner --target <your-project>/.agents/skills
```
