# Skills for the Loop

面向 AI4Science 科研与竞赛的技能库。第一阶段 **Information** 帮你从已有资料里找出值得补读的原文，判断新证据改变了哪条结论，并把下一步交给队友。

[使用指南](START.md) · [交接复核卡](CHECK.md) · [工具说明](tools/README.md) · [验证记录](evals/README.md) · [能力目录](catalog.json)

## 第二阶段 · Logs & Memory

昨天交付的结果今天有了更正。哪部分还能沿用，下一班先查哪里？

从[使用指南](logs-memory/START.md)或[末班车与星图练习](logs-memory/examples/logs-memory/try.md)开始。按[交班流程](logs-memory/workflows/logs-memory/handoff.md)写一段能直接转发的记录，让队友只用前件和次日材料追加更新。转交前用[复核卡](logs-memory/CHECK.md)确认原话、版本、责任人和重开条件。

[记录模板](logs-memory/templates/logs-memory/record.md) · [文件核对工具](logs-memory/tools/logs-memory/README.md) · [工具测试](logs-memory/evals/logs-memory/README.md) · [13 项能力目录](logs-memory/catalog.json)

本模块无需安装新 Skill。运行模块示例前，请从仓库根目录执行 `cd logs-memory`。文件摘要一致只能说明字节相同，是否签收需要另查回执。

## 从一个问题开始

例如，公开榜单的说明栏链接了一个 GitHub 仓库。能把分数写在仓库的某次提交旁吗？

从[汐桥杯周报](examples/try.md)开始。先按第一条请求读博客和仓库，再把首稿交给另一位队友，由对方根据次日的更正和榜单更新判断。做完再对照[首日记录](examples/first.md)和[回访结果](examples/revisit.md)。

也可以从[纸舟书库](examples/columns/try.md)开始，看看论文勘误如何改变研究方案，以及哪些结论仍需实际测试。两套练习都使用虚构的本地材料。

## 在自己的项目中使用

[下载完整目录](https://github.com/Chemit797/skills-for-the-loop/archive/refs/heads/main.zip)并解压，或运行下面的命令。

```sh
git clone https://github.com/Chemit797/skills-for-the-loop.git
cd skills-for-the-loop
```

保留目录结构，在仓库根目录让助手读取下表对应的文件即可。手工使用无需安装插件或 Python。

| 现在要做什么 | 从哪里开始 | 应该得到什么 |
| --- | --- | --- |
| 查漏博客、代码仓库和榜单，决定先读什么 | [discover-sources](skills/discover-sources/SKILL.md) | 优先读的段落、跳过理由和未查范围 |
| 比较上次和本次的来源清单 | [source_diff.py](tools/README.md) | 两份清单的差异、变化的文件和中间访问状态 |
| 结合论文、讨论与更正更新研究判断 | [研究交接流程](workflows/research-handoff.md) | 带原件定位的改写、证据缺口和下一步 |
| 给下一次回访留记录 | [来源记录模板](templates/source-record.md) | 已读范围、版本、判断和重查条件 |

将自己的脱敏材料放在本地的 `local/` 目录中。这个目录已由 Git 忽略。把括号里的内容换成你的问题和时间，再交给助手。

> 请按 `skills/discover-sources/SKILL.md`，只查 `local/` 中的索引及获准原件。截至〔时间与时区〕，〔这条研究判断〕还成立吗？请先给建议改写，指出最值得读的两处原文、哪些段落可以跳过、还缺什么，以及何时重查。保留旧稿。

若只需核对指定片段，直接限定文件和段落即可。转交结论前，请按[复核卡](CHECK.md)检查时间对应的动作、缺证范围、分数归属和数字分母。

## 用两份快照试跑

可选的比对工具只用 Python 3.11 及以上版本的标准库。在仓库根目录运行以下命令。

```sh
python -I -B -X utf8 tools/source_diff.py examples/harbor/first.json examples/harbor/revisit.json
```

在输出的 JSON 中，`issues` 应为空，`comparison.only_after` 只有榜单网址，`comparison.changed_digest` 指向专栏目录 `notes/index.md`。再去[新目录](examples/harbor/notes/index-2.md)看更正，判断周报要改哪一句。

当前版本只处理获准的本地材料。取得新快照后手动回访。工具不联网，也不定时监控。

## 关联项目

[AI4Science 科研工作流](https://chemit797.github.io/ai4science-workflow/#/skills/library)介绍技能在科研流程中的位置。网站的静态发行文件维护在 [Chemit797/ai4science-workflow](https://github.com/Chemit797/ai4science-workflow)。

本仓库采用 [MIT 许可证](LICENSE)。使用外部资料时请另行核对其授权范围。
