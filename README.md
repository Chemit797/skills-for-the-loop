# Skills for the Loop

一套可离线使用的研究工作流程。它帮你查到原件、留下事前判断，并在新证据到达时把改动交给下一位队友。

[按问题选入口](START.md) · [下载完整 ZIP](https://raw.githubusercontent.com/Chemit797/skills-for-the-loop/main/downloads/skills-for-the-loop-2026-12-28.zip) · [校验文件](https://github.com/Chemit797/skills-for-the-loop/tree/main/downloads) · [中英文技能库](https://chemit797.github.io/ai4science-workflow/#/skills/library)

## 先试一次交接

> 夜班只够做一件事。听说新筛法能省一半时间，今晚该试吗？明早收到更正，哪些建议要改？

打开[岬角观测站的夜班记录](examples/phase5/try.md)。先看交接簿和样片簿，写下建议。再按时间打开组长决定和作业回执，留一段能直接转发的交班话。第二天，换一个人只凭交班话和补件追加订正。每一步都有单独的示范，先自己作答再对照。

## 手头有具体问题时

| 我需要做什么 | 工作入口 | 可以直接用的材料 |
| --- | --- | --- |
| 找到原始出处，核实博客、论文或榜单上的说法 | [Information](information/START.md) | [来源发现 Skill](information/skills/discover-sources/SKILL.md) · [快照比对](information/tools/README.md) · [周报练习](information/examples/try.md) |
| 接昨天的工作，确认哪些决定仍有效 | [Logs & Memory](logs-memory/START.md) | [交班记录](logs-memory/templates/logs-memory/record.md) · [转交前复核](logs-memory/CHECK.md) · [两次接班练习](logs-memory/examples/logs-memory/try.md) |
| 只够验证一种方案，先选哪个？结果回来后怎么改判？ | [分析、决策与复盘](phase3/START.md) | [事前决定卡](phase3/templates/phase3/decision.md) · [比较读数](phase3/tools/phase3/README.md) · [声桥项目](phase3/examples/phase3/analysis/try.md) |
| 从一句看板结论查回数据、代码版本和运行记录 | [数据、代码、文件与看板](phase4/START.md) | [溯源记录](phase4/templates/phase4/provenance.md) · [清单核对](phase4/tools/phase4/README.md) · [书库换机练习](phase4/examples/phase4/board/try.md) |

下载后保留目录结构。手工阅读只需文本阅读器。可以把下面的问题交给助手，明确本次可读范围。只核一个字段时，直接给该段材料即可。

> 截至〔时间和时区〕，只查〔获准目录和版本〕。这条结论还能用于〔具体决定〕吗？请给出建议、原件位置、证据缺口和下一位应做的检查。保留旧稿，更正另写。

[总目录](catalog.json)按原编号收录 67 项研究动作。四模块共 19 条资产登记，含 8 条流程、5 条模板、5 条工具和 1 个可选 Skill。跨模块共用件按模块分别登记。每项外部依赖都列出手工做法。示例使用合成材料，私人记录请放在包外。

## 试跑和核版

工具使用 Python 3.11 或以上版本的标准库。在解压后的 `skills-for-the-loop/` 中试一次快照比对。

```sh
cd information
python -I -B -X utf8 tools/source_diff.py examples/harbor/first.json examples/harbor/revisit.json
```

检查输出中的 `issues` 为空。`comparison.only_after` 中有新增榜单网址，`comparison.changed_digest` 指向 `notes/index.md`。再读[新目录](information/examples/harbor/notes/index-2.md)判断哪一句要改。每个模块的其他命令也从对应模块目录运行。

[验证结果和使用限制](VALIDATION.md)区分程序测试、静态看板回放与人工试用。检查完整下载包时，使用[同版清单和校验器](https://github.com/Chemit797/skills-for-the-loop/blob/main/downloads/README.md)。仓库的 Code 下载包含维护文件，请使用本页的完整 ZIP 进行逐件核验。

升级时将新版解压到另一个空目录，保留旧包及其清单。核版后先用自己的典型问题试一次，再切换项目引用。遇到口径或版本冲突，恢复旧引用并保留新证据与订正。

## 版本和许可

2026-12-28 整库版。原 Information 的[入口](information/START.md)与[模块目录](information/catalog.json)收在 `information/` 下。Git 仓库保留旧版技能、工具、模板和示例的直达路径，完整 ZIP 仅收录一套 Information 文件。原有验证记录见[两套测试和交接试用](information/evals/README.md)。

本项目采用 [MIT 许可](LICENSE)。两张看板留存页里的图标附有 [Lucide](LUCIDE-LICENSE.txt) 与 [Feather](FEATHER-LICENSE.txt) 声明。详见[组件来源和再分发说明](NOTICE.md)。
