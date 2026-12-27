# 离线复跑与验证记录

仓库附带的样本均为自编合成记录。进入包含 `tools/` 和 `evals/` 的 Information 模块目录，用 Python 3.11 或更高版本运行。无需安装依赖。[工具说明](../tools/README.md)列出字段和退出码。

## 从一份清单开始

最小的输入只登记一个来源。可在 Information 模块目录创建 `local/`，将以下内容另存为 `local/now.json`，运行 `python -I -B -X utf8 tools/source_diff.py local/now.json`。结果中 `comparison` 为 `null`，`history` 里状态为 `listed`，没有访问记录。

```json
{"observed_at":"2026-01-01T00:00:00Z","rows":[{"table":"甲","id":"15","repo":"demo/example"}]}
```

## 比两份有文件回执的清单

[首表](source_diff/before.json)和[末表](source_diff/after.json)各有四行。允许核对本目录随包提供的纯文本副本。若只获准读清单，去掉最后一个开关。

```text
python -I -B -X utf8 tools/source_diff.py evals/source_diff/before.json evals/source_diff/after.json --verify-local
```

先看 `issues` 为空，再对照结果。

| 输出 | 样本中的含义 |
| --- | --- |
| `comparison.both` | `demo/example` 和 `demo/stable` 两次都在，大小写和编号变化不影响库键。 |
| `comparison.only_before` 与 `comparison.only_after` | 专栏网址在末表未列，镜像库 `demo/mirror` 只在末表出现。`same_hash_other_keys` 列出三个有同摘要回执的独立来源。 |
| `same_name` 与 `same_receipt` | 同一版里各有两处同名文件。只有旧表 #23 和回访 #21 是同键、同版、同路径、同摘要的回执，`all_verified` 为真。 |
| `comparison.changed_digest` | Information 模块目录的 README.md 在两个版本间摘要变化。工具不解释改了什么。 |
| `comparison.trees` 下 `demo/example` 的 `move_candidates` | 旧表 #15 的 doc/README.md 在新树缺席，回访 #15 的 notes/README.md 在旧树缺席，两份回执同摘要。可以核查是否迁移，单凭这两条不能认定改名。 |

加入[中途检查](source_diff/during.json)，再次传入相同首表来模拟重复导出。`snapshots` 只有三个时点，首份 `inputs` 为 `[1, 2]`。`comparison` 仍比首尾。`history` 中 `demo/stable` 依次为 `ok → unreachable → ok`，`demo/example` 中途未查，状态为 `unobserved`。

```text
python -I -B -X utf8 tools/source_diff.py evals/source_diff/before.json evals/source_diff/before.json evals/source_diff/during.json evals/source_diff/after.json
```

## 运行两套测试

```text
python -I -B -X utf8 evals/test_source_diff.py
python -I -B -X utf8 evals/test_cross_source.py
```

- [清单比对测试](test_source_diff.py)覆盖断链、路径越界、快照缺失、重复导出、非法时区偏移和跨日同刻等情形。
- [跨来源测试](test_cross_source.py)覆盖缺少正文、访问失败、镜像副本、版本缺失和摘要冲突。页面是否真的包含正文，需要先由人核实。

两套脚本在 `evals/` 下新建并清理临时样本，需要该目录可写。系统不支持创建的链接类型会标为 `skipped`，应单列。Windows、Python 3.12.7 的一次复跑中，第一套通过 25 项，因权限跳过 1 项目录符号链接测试，第二套通过 7 项。

## 如何理解试用结果

以下为开发期间的历史回放和小规模试用摘要。仓库只提供用于练习的[竞赛周报](../examples/try.md)和[论文勘误](../examples/columns/try.md)，未附历史原件和独立试题。上面的脚本只复核工具行为。

| 检查 | 观察结果 | 对使用者的意义 |
| --- | --- | --- |
| 历史清单配对 | 两批共 200 条脱敏记录。按文件名找到 24 对候选，按来源、版本、完整路径和摘要核对后剩 16 对，与独立计算一致。其中 10 对另核了两边的副本，6 对只有回执。 | 同名容易误配。回执相同也无法证明已读。 |
| 来源发现与选读 | 共用材料组与增加五条选读指导组各通过 18/18 项。正文分别打开 14 次和 13 次，耗时 205 秒和 249 秒。每种条件各测一次。 | 没有足够证据认定指导更快或更省阅读。只核指定片段时可直接作答。 |
| 两人连续交接 | 首段内容 4/5，接手段 5/5。首段把文件署时写成了提交时刻。更正另附，原判保留。 | 整体未全通过。转交前应逐项核对时间所指的动作。 |
| 换题复核 | 另一位试用者合用[交接流程](../workflows/research-handoff.md)和[复核卡](../CHECK.md)，一次新题内容 3/3，短文可用性 2/2。 | 单次成功不能区分两份指导各自的贡献。 |

各轮题目与评分标准不同，分数不可合并。阅读过程部分依赖自报，无法排除既往练习的影响。尚未验证联网搜索、长期跟踪或不同助手自动选用 Skill 的效果。
