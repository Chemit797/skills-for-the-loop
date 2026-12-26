# 离线比对来源清单

在包含 `tools/` 的本地目录运行 [source_diff.py](source_diff.py)。需要 Python 3.11 或更高版本，只用标准库。首次给一份 JSON，回访按观察先后给多份。默认只读点名的 JSON，不打开副本、不访问网址、不执行材料中的代码。结果以 UTF-8 JSON 写到标准输出。

```text
python -I -B -X utf8 tools/source_diff.py now.json
python -I -B -X utf8 tools/source_diff.py old.json now.json
```

只有明确获准读取清单中**全部** `local` 副本时才在末尾加 `--verify-local`。授权范围不一致时，先从自备脱敏表里去掉未授权的 `local` 字段。核摘要会读取整个文件。限读清单时不要加这个开关。

## 从已有记录取输入

每个快照用一个 UTF-8 对象。`observed_at` 填有时区的真实观察时点，格式如 `2026-01-01T00:00:00Z`。`rows` 是原表记录的数组。`complete` 可省略，只有确定该次清单在声明范围内完整时才填 `true`。它不表示仓库树完整。

把需要比的行抄成下列字段。未知字段省略，不补猜测值。一条来源有多个文件时，每个文件写一行并重复来源出处。保留原表与人工记录，程序不改写交接表。

| 字段 | 怎么填 |
| --- | --- |
| `table`、`id` | 表名和原号，原号建议写字符串，保留前导零。编号不参与跨表匹配。 |
| `repo` 或 `url` | 二选一。已核 GitHub 键写 `owner/repo`，英文字母忽略大小写。其他来源写已脱敏的规范 HTTP(S) 网址，逐字比较。先核原登记再统一别名，程序不会把网址猜成库键。 |
| `status`、`missing_item` | 省略状态等于 `listed`，仅表示列出。`ok` 表示观察成功，`unobserved` 表示本轮未查，`unreachable` 表示尝试访问未成功。`missing` 须用 `missing_item` 说明具体缺失的材料。 |
| `version`、`path`、`sha256` | 比文件时填已固定版本、区分大小写的完整相对路径及 64 位十六进制 SHA-256。路径用正斜杠。网页可用固定的快照编号。版本逐字比较，不自动扩展短提交号，也无法证明输入版本不可变。 |
| `local` | 可选。相对本 JSON 所在目录的副本文件名，用正斜杠。与原件 `path` 分开。 |
| `tree`、`registered_path` | 可选。同次同库同版的一条 `ok` 行可给该版**完整文件路径数组** `tree`。只有节选时省略。待核旧登记的完整路径另填 `registered_path`。 |

输入文件使用工作目录下的相对路径。仅在静态、已获准的本地目录使用，先移除个人信息、凭据和未授权字段。不要使用网络挂载或在核对过程中改写文件。工具拒绝父级跳转、绝对路径、设备名、链接和 Windows 重解析点。没有并发替换防护。

## 读输出

- **先看 `issues`。** 退出码 `0` 表示计算完成且未报输入问题，仍可能有未知项。`1` 表示有可定位的问题，如缺摘要、同版同路径的摘要冲突或副本断链。`2` 表示快照不可读、结构或时序无法解释，原因在标准错误，没有比较结果。不要跳过缺失的快照假装观察连续。
- `snapshots` 保留每次的 `observed_at`、`complete`、原表行与 `inputs` 参数序号。`ref` 由折叠后的快照序号和行号组成，均从 1 开始。`1.2` 指首份快照第二行。重复行保留 `duplicate_of`。同刻相同导出合看一次，同刻同表冲突会拒绝。同刻不同表允许并列，`simultaneous` 为真时没有先后含义。
- `history` 按规范键 `key` 和快照顺序列状态、版本和行号。缺行时，声明完整的清单记 `not_listed`，其余记 `unobserved`。缺键的行留在原快照并报问题，不计入差集。没有旧表时 `comparison` 为 `null`。
- `comparison.both`、`only_before`、`only_after` 只比较**首尾清单列出的键**。仅首表有表示末表没列，仅末表有表示首表没列。中间状态看 `history`。不能据此认定新发现、删除、实读或访问失败的原因。
- `same_receipt` 只列同键、同版、完整路径和摘要都相同的回执，`all_verified` 表示各行的副本都已核对。`same_name` 列同版同名异路径，`same_hash_other_keys` 保留摘要相同的独立来源。`comparison.changed_digest` 列首尾同键同路径、可比版本下的摘要差异，空数组也可能因为缺少可比回执。
- `comparison.trees` 按来源给 `incomparable`、`same_version` 或 `distinct_versions`。两份完整树的路径差集与清单差集分开。`move_candidates` 仅列跨时点不同版、旧有新无和新有旧无且摘要一致的路径组合。仍需另核迁移关系。`registered_check` 的 `present`、`absent` 或 `unknown` 仅针对该次固定树。
- 请求核副本后看每行 `local_check` 和复算值 `local_sha256`。`verified` 表示与回执一致，`mismatch` 表示不一致，`broken` 表示文件找不到，`unsafe` 表示路径拒绝，`unreadable` 表示读失败，`no_digest` 表示无有效回执可比。未授权时普通路径记 `unchecked`。

把原表原号、键、固定版本、位置、观察时间和变化带回来源记录。已读区段、已答问题、归属、影响和重开条件交由人或后续核验填写。
