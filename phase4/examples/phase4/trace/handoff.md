# 给周报编辑的首稿

青石书库合成项目，2026-06-18 10:20 UTC+08。建议将 [M14](project/memory/M14.md) 的内部周报句改为“东库六单中，四单有新旧路线的规划长度。这四单的新路线平均短 3 米”。不能写成六单的实走距离。

**数从哪里来。** [E14](project/evaluation/E14.md) 和 [L14](project/logs/L14.md) 取自同一作业 J14。09:45 可见的[运行回执](project/logs/附件/run.json)中，`opened` 指向[东库盘点表 07](project/data/附件/catalog.md) 的 E-701 v2，与取回单 F14 同版。西库试排表 07 的 W-035 v1 同别名，仅见登记，未见取回或本次实读依据。按条件单 K3 第 2 条，东库内部汇总需报有效单数，原表不得转发。

**手核。** J14 的 `entry`、`config` 对应 [r2 查询](project/code/附件/r2/route.sql) 和 [Q14 v1](project/code/附件/job.json)。[C14](project/code/C14.md) 的 r3 只建议下轮试用。按东库字段表 v2 和查询条件，[原表](project/data/附件/east/routes.csv) P05、P06 各缺一侧。P01 至 P04 旧、新合计 100、88 米，差额除以 4 得 3 米，与 J14 显示值一致。

**文件与下一步。** [清单](project/files.json)列四件。输入、查询和配置三个现件的字节数与完整摘要均符合清单及 J14。J14 的 `output` 与[入库回执 A14](project/evaluation/附件/archive.json) 的 `item` 同指 O14 v1，均为 52 字节且摘要一致。约定位置 `project/evaluation/附件/report.csv` 未见该件。建议归档岗按 A14 的 `item.slot` 另取副本，核原清单第 4 项及报表读数再补记。不符就保留冲突。尚无独立恢复或重跑复现依据。
