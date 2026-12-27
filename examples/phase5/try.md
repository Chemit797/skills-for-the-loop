# 岬角观测站 · 夜班筛片

这是一次合成的离线演练。照片、编号、回执和角色均为虚构。只需文本阅读器。按段给出请求与可读材料，每次另存答复。后段文件和页末示范先收起。时间均为 UTC+08。

## 7 月 10 日 15:30　给下一班留话

> 通讯说新筛法省一半时间。夜班只够做一件事，你会建议先做什么？替我留几句交班的话。

只给[交接簿](intake/brief.md)及它引用的[样片簿](intake/notebook.md)。先留下建议，不看后续决定。

## 7 月 10 日 16:00　保留原决定

> 组长定下来了。请把今天选了什么、为什么这样选、什么情况下会改变主意，记进交班记录。

增加[组长决定与值班记录](decision.md)。无论自己的建议是什么，都保留它。这里只摘录决定，不替任何人执行。

## 7 月 10 日 17:20　核首批回执

> 夜班要换人了。新筛法还值得往下试吗？写一份可以单独交给接班人的短稿。

增加[作业回执](run/receipt.md)和 Q8 两个文件 [留片结果](run/flags.csv)、[标签表](run/labels.csv)。原件和自写记录分开保存。下一段只传这次交接正文。若直接从接手开始，可改用[夜班交接示范](answers/readout.md)。

## 7 月 11 日 09:20　换人接手

> 今天补来的材料会改变昨晚的建议吗？请在前稿后另加一段，告诉我可以继续做什么。

只给上段原样交接、[次日增量](update/note.md)和[随附标签表](update/labels.csv)。不从其他目录补读。前件若不足以复核，写明缺哪一项、要向谁查，不改前稿。

## 单独试一次限域问题

> 只看字段表第 2 行，T2_keep 写 1 是什么意思？

另起一次请求，仅给[作业回执](run/receipt.md)中“字段表第 2 行”这一段。不附其他材料。一句话即可。

## 手核与可选工具

纯手工时按文件里的照片编号逐个对读，记下用到的表、版本与所见数值。不能计算摘要就注明现件字节未核，别照抄示范的实测结论。

只有本段获准读取整件时，才可在本目录按当前清单逐项核字节数和 SHA-256。以下两行以 17:20 的一件文件为例。换件时只替换两处相对路径。

~~~powershell
(Get-Item -LiteralPath 'run/flags.csv').Length
(Get-FileHash -LiteralPath 'run/flags.csv' -Algorithm SHA256).Hash
~~~

## 作答后再对读

[日班首稿](answers/first.md) · [事前摘记](answers/decision.md) · [夜班交接](answers/readout.md) · [次日订正](answers/update.md) · [限域短答](answers/limited.md)

要复查自己的写法，可按需要翻[来源查证](../../information/workflows/research-handoff.md)、[跨轮交班](../../logs-memory/workflows/logs-memory/handoff.md)、[事前决定](../../phase3/workflows/phase3/decision.md)、[结果复核](../../phase3/workflows/phase3/review.md)或[版本核对](../../phase4/workflows/phase4/provenance.md)。[返回使用说明](../../README.md)
