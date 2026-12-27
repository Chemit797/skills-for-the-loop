# 在自己的目录复查

只想看结论时，直接读[交接首稿](../../examples/phase4/trace/handoff.md)和[补件后的更新](../../examples/phase4/board/handoff.md)。如果要亲自对账，保留原样解压目录，使用下列命令。离线运行需要 Python 3.11 或更新版本，无第三方依赖。用终端进入 `phase4/`，两个脚本均会在 `evals/phase4/` 下创建自己的临时目录，结束后清理。

## 一次看清补件和更正的区别

```text
python -I -B -X utf8 evals/phase4/replay.py
```

[回放脚本](replay.py)只接受随包的固定版本，自行准备练习副本。它核的是[保存的旧页](../../examples/phase4/board/views/first.html.txt)和[新版留存页](../../examples/phase4/board/views/rebuilt.html.txt)内嵌的记录，不会打开浏览器、执行 SQL 或重建页面。读取范围可查脚本中的 `PINS`。脚本不取用其他项目文件。

输出的 `checks` 中有 11 项。每行 `expected` 和 `actual` 的前四个数表示检查覆盖，第五个数是该次工具退出码。整条演练命令退出 0 才表示各次都符合预期。

| 查看位置 | 读法 |
| --- | --- |
| `board` 行 | 应收、实收、实比、字段相符。追加订正后旧页为 7、5、5、5，退出 1。换看新版为 7、7、7、7，退出 0 |
| `files` 行 | 清单列项、读到、可比、两项都相符。首查 4、3、3、3，缺报表。补件后 4、4、4、4 |
| `planning` | 六单中仅四单有配对的规划长度。旧合计 100 米，新合计 88 米，每单平均差 3 米 |
| `restored` | 空目标按原清单恢复的四件，逐件报告相对路径、字节数与 SHA-256 |
| `extra_detected_by_inventory` | 另加一件后，列项检查仍通过。盘点授权目标的全部相对路径，才能发现多出的文件 |

想逐步重建时按[分步说明](../../examples/phase4/board/replay.md)另备受信任的生成器。可以不备生成器，从留存页手工核对。带生成器的历史实测另见[实测分支](../../examples/phase4/board/checks.md)。

## 检查工具的异常处理

```text
python -I -B -X utf8 evals/phase4/test_scope.py
```

[合成用例](test_scope.py)在临时副本内构造输入，并检查输出、退出码和原件是否保持不变。本次记录为 41 项符合预期，零跳过。若运行环境无法创建特定文件系统链接，按实际 `skipped` 列出遗漏，不把跳过计作通过。

若要核自己的材料，先确认已获准读取清单及其所列的整件文件。请按[工具说明](../../tools/phase4/README.md)调用[清单和看板核对程序](../../tools/phase4/check_scope.py)。它会加载固定版本的[路径和摘要依赖](../../tools/source_diff.py)，须保留两者相对位置。核对程序不替你决定文件归属或许可。没有获准盘点整个目录时，不要把清单相符写成目录里只有这些文件。

[结果与局限](RESULTS.md) · [机器可读实测](observed.json) · [返回入口](../../START.md)
