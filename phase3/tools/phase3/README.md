# 核对一对读数和表内名次

可选。只在已有两条可定位的记录和明确比较规则时使用。若直接看原表即可回答，可以跳过。工具只核输入中的声明和算术。条目如何对应工件、口径是否真的相同、是否有资格入表、因果与签收均由人核实。

[compare_scores.py](compare_scores.py) 只需 Python 3.11 或更新版本的标准库。它从标准输入读一份完整的 UTF-8 JSON，向标准输出写一行 JSON。不接收文件路径，不打开附件或联网。只传获准整份读取的脱敏输入。保留原始回执、位置和观察时点，另存复算结果。

在含 `tools/` 的目录运行。将下列相对文件名替换为自己的输入。PowerShell 设置仅作用于当前进程，命令结束恢复。

```powershell
$priorEncoding = $OutputEncoding
try {
    $OutputEncoding = [System.Text.UTF8Encoding]::new($false)
    Get-Content -Raw -Encoding UTF8 -LiteralPath 'input.json' | python -I -B -X utf8 tools/phase3/compare_scores.py
    $LASTEXITCODE
} finally { $OutputEncoding = $priorEncoding }
```

```sh
python -I -B -X utf8 tools/phase3/compare_scores.py < input.json
```

## 输入约定

顶层对象只含以下七个字段。标识、版本和口径均用非空、无首尾空白的字符串，逐字匹配。先从计划取预期条件，再从各条回执独立抄录实际字段。未知值不要起统一的占位名。

| 字段 | 含义 |
| --- | --- |
| `basis` | 恰含 `panel` 面板、`metric` 指标、`unit` 单位、`scope` 统计范围、`rule` 计分规则版本。分区、批次、样本集和观察窗口等差别应能从口径中辨认 |
| `versions` | 计划内条目标识到预期工件版本的对象，覆盖本次拟纳入排名的所有行。两件可以按计划采用不同版本 |
| `pair` | 两个不同的计划条目标识组成的数组，始终用第一件减第二件 |
| `direction` | `higher` 越高越好，`lower` 越低越好。只影响名次 |
| `places` | 展示与差值舍入共用的小数位数，整数 0 至 18 |
| `rounding` | `half_up` 最接近且恰半时远离零，或 `half_even` 最接近且恰半时取偶。没有约定就不要用脚本替人选规则 |
| `rows` | 回执行数组。一个条目标识限一行。重复导出或同一条目多个时点须先由人核清 |

每行是对象，`id` 必填，须能回指具体条目。其余只收以下字段，缺证可省略。不同工件复用同一原号时，先保留表名和版本来区分。若不能确定对应关系，保留待核。

- `version` 是回执所指版本，`basis` 是实测口径对象，字段与顶层同名。缺项或与计划不符的行不入表。
- `eligible` 是预先核定的布尔资格。`state` 取 `visible`、`hidden` 或 `missing`。仅当资格为 `true` 且明示可见才读分数，排除行的分数字段不作数值检查。
- `raw` 为给定精度下的原值，`display` 为实际展示值。两者都用普通十进制字符串，可带负号，整数至多 30 位，小数至多 18 位。缺值省略或用 `null`，不得拿零填空。展示值须恰好保留 `places` 位。两值齐备时按声明规则交叉核对，冲突记 `display_mismatch` 并排除该行。

最小可算原值差的输入含上述七个顶层字段。两条回执各有 `id`、`version`、完整 `basis`、`eligible`、`state` 和 `raw`。只有截图或抄表的展示精度时，把末项改为 `display`。保留展示末尾的零。原值取自确有该精度的记录，舍入规则和展示位数取自明确的计分或呈现约定。人工四舍五入的数不能当作更高精度原值。

## 读输出

先看 `excluded` 中每个未纳入原值排名的条目和原因。`rows` 是输入行数，`denominator` 是通过上述核对且有原值的行数。缺行、计划外条目和仅有展示值的行均不计。只给一对时，名次仅在这对里成立。即使提供更多行，仍须另证整榜覆盖及入榜规则。

- 缺证看 `missing_row`、`missing_字段名`、`unknown_state` 和 `unknown_eligibility`。已标隐藏或缺分看 `hidden`、`missing`。未给出可见数值记 `missing_score`，仅有展示值记 `display_only`。
- 回执不符看 `wrong_字段名` 和 `display_mismatch`。计划外或不合资格分别记 `unplanned`、`ineligible`。即使所选两条可算，也要报告对分母有影响的排除项。
- 非法输入看退出码 2。缺顶层字段、重复行号或展示位数错误时先核原表，不自动改值。

| 退出码 | `status` | 可以读到的内容 |
| --- | --- | --- |
| 0 | `ok` | 两件都有有效原值。`raw_delta` 用原值相减，`rounded_delta` 用该差值舍入。两件也有展示值时，`display_delta` 用展示值直接相减 |
| 1 | `display_only` | 只能复算展示差。即使差为零，也不反推原值、并列或名次 |
| 1 | `unavailable` | 无共同的可算读数，差值、并列和名次留空 |
| 2 | 无 | 输入结构、数值或参数有误，标准错误说明原因，标准输出为空 |

`raw_tie` 只比较给定原值是否相等。`ranks` 按每件的原值计算，名次等于严格优于该件的有效条目数加一。相等者共享最小名次，`tie_count` 包含自身。没有原值名次时均返回 `null`。这些是复算字段，不能代替平台名次、评审或正式决定。
