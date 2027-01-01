# memory/ — 记忆沉淀与接力

跨会话/切模型接力包、通用实验谱系账本、Memory Bank 与历史经验检索

```text
memory/
├── compound-knowledge               [外部精选]          按「症状→根因→否决→规则→反例」沉淀复用知识卡
├── context-handoff                  [自研]   +scripts 生成一页有界跨会话/跨模型接力单，禁止倾倒原始长对话
├── experiment-lineage               [自研]   +scripts 通用实验谱系 JSONL 账本（父子改动、同口径涨跌与防重）
├── kaggle-experience                [存量收编] +scripts 只读检索本地竞赛案例库（支持环境变量配置路径）
├── memory-bank                      [外部精选] +scripts 初始化零数据库分层 Markdown Memory Bank 持久状态
└── research-wiki                    [存量收编] +scripts 持续维护课题领域 Markdown 知识库与增量词条
```

## 按需安装

```bash
python scripts/install.py --module memory --target <your-project>/.agents/skills
# 或单装一个 Skill：
python scripts/install.py --skill compound-knowledge --target <your-project>/.agents/skills
```
