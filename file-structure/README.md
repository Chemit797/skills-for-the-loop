# file-structure/ — 项目目录与卫生

科研项目三档脚手架、文件断链与重号巡检、上下文瘦身与 Skill 制作工具

```text
file-structure/
├── doc-and-context-trimmer          [自研]   +scripts 检测臃肿 AGENTS/RUNBOOK，将动态状态剥离到 CURRENT.md
├── research-project-scaffold        [自研]   +scripts 一键生成 minimal/competition/paper 三档标准目录与精简 AGENTS.md
├── skill-creator                    [存量收编] +scripts 创建、修改与校验标准 Agent Skill 的元工具
└── workspace-lint-auditor           [自研]   +scripts 巡检 Markdown 重号、断链、缺字段、超大文件与保护文件摘要
```

## 按需安装

```bash
python scripts/install.py --module file-structure --target <your-project>/.agents/skills
# 或单装一个 Skill：
python scripts/install.py --skill doc-and-context-trimmer --target <your-project>/.agents/skills
```
