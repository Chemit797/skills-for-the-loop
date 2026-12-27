# 青石书库 · 从旧看板接手

> 周报要交了。看板里的路线结论还能用吗？请把我换目录后能接着查的依据也留下。

这是[来源核对首稿](../trace/handoff.md)的后续。业务时间均为 2026-06-18 UTC+08，项目、回执与报表均为合成演练。可以只用文本阅读器。先按下面四步各留一句当时能确认的事，再看[更新后的交接](handoff.md)。

| 读到哪一步 | 本步可用的材料 | 试着回答 |
| --- | --- | --- |
| 10:20 首查 | [原候选句 M14](../trace/project/memory/M14.md)、[首稿](../trace/handoff.md)、首件的 `trace/project/`、[初版页面](views/first.html.txt) | 先看哪份记录？缺的到底是哪一件？ |
| 10:40 补件 | 增加[交付单 F15](arrival/logs/附件/return.md)和[随单文件](arrival/evaluation/附件/report.csv) | 现在哪一步有了新证据？ |
| 11:00 订正，仍看旧页 | 增加[补件记录 L15](amend/logs/L15.md)及[订正 M15](amend/memory/M15.md) | 当下交给编辑哪句话？旧页能否反映它？ |
| 重建后 | 再给[新版页面](views/rebuilt.html.txt) | 原候选句是否保留？怎样定位接替它的记录？ |

## 手工回查

从 [M14](../trace/project/memory/M14.md) 的 `refs` 读 [E14](../trace/project/evaluation/E14.md)、[L14](../trace/project/logs/L14.md)，再看 [D14](../trace/project/data/D14.md) 和 [C14](../trace/project/code/C14.md)。核作业 J14 的 [output](../trace/project/logs/附件/run.json)、[A14 的 item](../trace/project/evaluation/附件/archive.json) 和[原清单第 4 项](../trace/project/files.json)。拿到 F15 后，再查它所列版本、来源位置、时间和随件。无法算摘要时保留字节未核。

首件与新增材料分别存放。把 `trace/project/`、`board/arrival/`、`board/amend/` 依次看作同一空白项目根下的内容，每次只增加新路径。例中 L15 的 `source` 从 `logs/` 查，指向补件中的 `logs/附件/return.md`。原目录没有被修补。

两页以 `.html.txt` 原字节留存，不需启动浏览器或页面脚本。用文本编辑器找 `id="files"` 的 JSON，读 `records` 与 `issues`，与[初版应收表](records-first.json)和[订正后应收表](records-now.json)逐项核对。表单示例里的文字不算收录。没有页面时仍可查原件，页面时效留待核。

[换目录复跑](replay.md) · [实测与异常分支](checks.md) · [回到流程](../../../workflows/phase4/workspace.md)
