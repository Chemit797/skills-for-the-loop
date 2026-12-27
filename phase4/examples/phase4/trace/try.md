# 青石书库 · 核一句周报

这是一套合成的本地记录，所有时间为 UTC+08。作业和入库回执是演练材料。只读文本，不执行附带的查询。两种问法分开试，先保留自己的答复，再读对应示范。

## 从摘记接手

> 书库周报里那句“平均少走 3 米”能直接用吗？帮我留一段能转交给编辑的话。

截至 2026-06-18 10:20，先给[内部周报候选句 M14](project/memory/M14.md)和 `project/` 内的只读材料。读者可以自己选读。作答后对照[首稿](handoff.md)。

**没有看板也能查。** `refs` 里的编号对应同名记录，起点后的栏目是 [evaluation](project/evaluation/E14.md)、[logs](project/logs/L14.md)、[data](project/data/D14.md)、[code](project/code/C14.md)。记录头的 `source` 从该记录所在目录找。配置、回执与[四件清单](project/files.json)中的本地路径从 `project/` 找。清单按 J14 的输入、查询、配置和输出顺序摘录，与 J14 只算一份运行依据。

**可选的单件核对。** 在 `project/` 目录中用 PowerShell 读取清单第 1 项所指文件，分别与该项的 `bytes` 和 `sha256` 核对。其他项可按清单逐件换路径，只记实际检查过的范围。

```powershell
(Get-Item -LiteralPath 'data/附件/east/routes.csv').Length
(Get-FileHash -LiteralPath 'data/附件/east/routes.csv' -Algorithm SHA256).Hash
```

没有摘要工具，仍可对读原号、版本、字段、查询和回执，按行手算。现件字节未核，不沿用示范中的核验范围。请保留初稿和原件供下一次接手。

## 只问一个字段

> 只看东库字段表第 3 行，new_m 是什么，NA 怎么读？

单独给[来源摘录](project/data/附件/catalog.md)中“东库字段表 v2 第 3 行”这一段，不附其他记录或工具。答一句即可。答完看[限域示范](limited.md)。

[回到查证流程](../../../workflows/phase4/provenance.md)
