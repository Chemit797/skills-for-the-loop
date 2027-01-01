# information/ — 信息获取与核验

赛题规则提取、多源情报搜集去重、增量追踪、论文检索精读与核验分工

```text
information/
├── alphaxiv                         [存量收编] +scripts 检索与阅读 alphaXiv 论文讨论与摘要
├── deepxiv                          [存量收编] +scripts 抓取与整理 arXiv/deepXiv 论文结构化内容
├── literature-download              [存量收编]          按 DOI / BibTeX / 书单批量下载论文 PDF
├── multi-source-intel-harvester     [自研]   +scripts 多源搜集 GitHub/博客/榜单说明/讨论贴并去重初筛
├── openalex                         [存量收编] +scripts 通过 OpenAlex 检索论文元数据、引用与作者
├── paper-intensive-reading          [存量收编]          生成论文精读导读并沉淀关键结论卡片
├── research-roundup                 [存量收编] +scripts 多源资料逐条核实说法、评证据等级与团队分工交接
├── source-watch-diff                [自研]   +scripts 对比两版来源快照，识别真改动与临时不可达
└── task-rule-extractor              [自研]            从赛题或课题规则提取目标、公式、时区截止与禁区
```

## 按需安装

```bash
python scripts/install.py --module information --target <your-project>/.agents/skills
# 或单装一个 Skill：
python scripts/install.py --skill alphaxiv --target <your-project>/.agents/skills
```
