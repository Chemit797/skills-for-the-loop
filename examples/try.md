# 试一遍汐桥杯的周报选读

这是自编的离线演示。赛事、仓库、网址、版本和时间均为虚构，文件可直接打开。以包含 `skills/` 和 `examples/` 的样包根目录为起点。无需安装技能或访问网站。把下方每段请求单独交给队友，完成一段再给下一段。

## 第一次，没有旧表

> 请按 `skills/discover-sources/SKILL.md` 帮我查汐桥杯 2026 的博客和 GitHub。周报里能写“周表甲实际用了东、西、南三站等权平均”吗？只用 `examples/harbor/first.json` 的 `local` 副本和它们链接到的包内原文，截止 2026-05-04 08:15 UTC。正文最多开两份，清单和专栏目录不计。告诉我该怎么写、跳过了什么，留一份下次能接着用的记录。不要读示范答案。

## 第二次，把上次答复交给另一位队友

> 请按 `skills/discover-sources/SKILL.md` 接着上次的记录查汐桥杯 2026。到 2026-05-05 08:15 UTC，周报哪句话需要改？榜单原号 7 的分数能写到公开代码版本旁吗？只用上次答复、`examples/harbor/first.json` 和 `examples/harbor/revisit.json` 两份快照的本地材料及其包内引用。最多开三份正文，榜单算一份，清单和专栏目录不计。告诉我先补读哪一段、还缺什么、什么时候再核，不改上次记录。

可把[首日交付](first.md)作为第二次的旧记录。完成后再看[回访交付](revisit.md)。示例里的“读了”仅指模拟队友按题选读的段落。演示之外的作者检查和副本摘要计算另计。

## 只问两行回执，不触发查漏

> 只看 `examples/harbor/first.json`，首日仓库 #2 和 #3 能当作同一文件吗？不要打开副本或跟链接。

可直接答「不能。同一提交下，#2 的 `README.md` 和 #3 的 `reports/README.md` 路径不同，回执摘要也不同。未打开副本。」不需要另找专栏或填写交接表。

## 核对清单与选读记录

两份快照使用[工具的输入格式](../tools/README.md)。`local` 相对该 JSON 文件，`path` 是原件路径。有 Python 3.11 或以上版本时可运行以下命令，结果为终端中的 JSON。第一次只跑第一条。

```text
python -I -B -X utf8 tools/source_diff.py examples/harbor/first.json
python -I -B -X utf8 tools/source_diff.py examples/harbor/first.json examples/harbor/revisit.json
```

第二条命令的 `comparison.only_after` 只有榜单网址。专栏仍在 `both`，但 `comparison.changed_digest` 显示 `notes/index.md` 变了。打开新版目录才见更正。仓库的 `same_receipt` 只覆盖已列文件，是否要读另一节还要看上次答了什么。两次都没给完整目录树，`comparison.trees` 的 `incomparable` 表示无法比较整棵树。

填[可选来源记录](../templates/source-record.md)时，从 `snapshots` 取 `observed_at`，从各行取 `table`、`id`、`key`（源自 `repo` 或 `url`）、`version`、`path` 和 `sha256`。保留原号。页面内引用、实读区段、已答问题、其他时点、判断及重开条件另记。没有工具可直接对照两份原表。

### 单独复跑工具样本

下列命令只用于随包提供的另一组授权合成副本。`--verify-local` 会读取本地副本核对摘要，限读清单时不要加。

```text
python -I -B -X utf8 tools/source_diff.py evals/source_diff/before.json evals/source_diff/after.json --verify-local
```

首尾快照的 `comparison.both` 有 `demo/example`、`demo/stable`。`only_before` 中的专栏网址只说明末表没列。`only_after` 中的 `demo/mirror` 与别库有同文，仍保留独立入口。旧表#15 的 `doc/README.md` 与回访#15 的 `notes/README.md` 摘要相同，工具列为 `move_candidates`，更名原因和关系须另核。

按时间在两个文件参数之间加入 `evals/source_diff/during.json`，`comparison` 仍只比首尾，`history` 中 `demo/stable` 依次为 `ok → unreachable → ok`，中途访问失败的原因未知。缺省 `status` 只表示列出，`unobserved` 表示本轮未查，`missing` 要用 `missing_item` 注明缺的文件或记录。这些状态都不能证明来源被删除或正文已读。
