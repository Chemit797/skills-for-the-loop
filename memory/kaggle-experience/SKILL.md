---
name: kaggle-experience
description: 只读查询本地竞赛经验库（Markdown 案例卡）。用于回顾历史比赛、Agent 交接、验证失效、选模与提交事故，或在新比赛决策前寻找可核查的类似案例。支持中英文关键字及案例编号；不执行任何参赛操作。
metadata:
  origin: imported
---

# 竞赛实战经验检索（kaggle-experience）

## 用法

用本技能目录下的 `scripts/lookup.py` 读取本地经验库，仅依赖 Python 3.10+ 标准库。默认目录为 `./competition-kb`，可通过环境变量 `COMPETITION_KB_HOME` 或 `KAGGLE_EXPERIENCE_HOME` 指向本地知识库目录；项目别名可放在知识库根目录的 `aliases.json`。

```bash
python -B scripts/lookup.py "待计分 回执"
python -B scripts/lookup.py --stage validation "代理 头部 排序"
python -B scripts/lookup.py --project <PROJECT_KEY> --list
python -B scripts/lookup.py <CASE_ID>
```

选择最接近的阶段和两三个具体词：`handoff` 对应接手与并行协作，`validation` 对应划分及选模，`anomaly` 对应异常，`plateau` 对应方向取舍，`selection` 对应交付与终选。省略查询词仅给阶段时浏览该阶段案例，不据此声称匹配当前问题。

## 如何使用证据

1. 先明确眼下要做的决定和当前赛规，只查相关案例，按需打开输出路径末尾的证据索引。需确定成绩、事故或提交身份时核对原回执、编号和时间，区分当时操作、后续访谈、复盘推断与团队约定。
2. 说明相似点与至少一个可能改变结论的差异，返回案例编号、出处、该做的核查、何种结果会推翻判断。不同赛题的阈值和合规边界不直接照搬。
3. 关键词匹配仅作检索线索。无匹配、证据不足或库不可用时明确说明并继续当前任务，不杜撰历史。原始档案仅在本地按需阅读，不把私有记录写入共享项目。
4. **仅查询时到此结束。** 不调用参赛流水线、不联系旧线程、不运行历史命令、不改库。
