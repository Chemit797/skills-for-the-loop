# 成绩复算的合成练习

材料均为自编的秒数，不涉及真实提交。保留同级 `tools/` 和 `evals/` 结构，在可写副本的根目录运行。Python 3.11+，仅用标准库。输入字段与退出码见[工具说明](../../tools/phase3/README.md)。

## 两个独立输入

[正常表](normal.json)比较 A v2 和 B v1。计划中两者就应取不同版本。P1 板记录误差，单位秒，越低越好。按两位、恰半远离零的规则计算。

- A 的 1.1151 减 B 的 1.1049 为 0.0102，先作差后舍入为 0.01。展示值 1.12 减 1.10 得 0.02。两种算式对应不同输入。
- 6 行中 E 没有分数，F 明示无资格。有效分母为 4，按严格更小的行数加一排名。B 第 1，A 与 C 原值相同并列第 2。D 虽也展示 1.12，原值 1.1200，排第 4。
- 可在自己的副本把 `pair` 改成 `["A","D"]`。两者原值差 −0.0049，舍入后为 0.00，展示差也为 0.00，`raw_tie` 仍为 `false`。删去所有 `raw` 后只剩展示差，`raw_tie` 和 `ranks` 均应为空。

[错配表](blocked.json)的 A 回执指向 v0，计划要求 v2，B 在另一面板。预期分别标 `wrong_version`、`wrong_panel`，分母为 0。不能把两条回执拼起来判优。

## 复跑

```powershell
$priorEncoding = $OutputEncoding
try {
    $OutputEncoding = [System.Text.UTF8Encoding]::new($false)
    Get-Content -Raw -Encoding UTF8 -LiteralPath 'evals/phase3/normal.json' | python -I -B -X utf8 tools/phase3/compare_scores.py
    $LASTEXITCODE
    Get-Content -Raw -Encoding UTF8 -LiteralPath 'evals/phase3/blocked.json' | python -I -B -X utf8 tools/phase3/compare_scores.py
    $LASTEXITCODE
    python -I -B -X utf8 evals/phase3/test_compare_scores.py
    $LASTEXITCODE
} finally { $OutputEncoding = $priorEncoding }
```

```sh
python -I -B -X utf8 tools/phase3/compare_scores.py < evals/phase3/normal.json
python -I -B -X utf8 tools/phase3/compare_scores.py < evals/phase3/blocked.json
python -I -B -X utf8 evals/phase3/test_compare_scores.py
```

顺次预期是 `ok` 退出 0、`unavailable` 退出 1、测试套件退出 0。第二条特意核错配，请单独运行，避免出错即停的环境跳过第三条。

[测试脚本](test_compare_scores.py)在本目录下建临时工作区，只复制核对程序。两份输入及逐项变体均通过标准输入交给脚本。测试输出 JSON 记录每次退出码与实际结果，`failed` 和 `skipped` 分列。拒绝非法输入时核标准输出为空。运行前后复核程序和两份输入的字节。无需读取本目录外的资料或先前交件，程序文件除外。
