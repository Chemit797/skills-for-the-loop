# 一份本地文件的离线复跑

这里的输入为合成字节，无需仓库名、网址、观察时间或项目配置。两份文件各 29 字节，无末行换行。[原件](fixtures/note.txt)与[变体](fixtures/changed.txt)只相差最后一个字节。命令从包含 `tools/`、`evals/` 的样包根目录运行。

## 直接试

```text
python -I -B -X utf8 tools/logs-memory/check_file.py evals/logs-memory/fixtures/note.txt --sha256 60c530ea7ffc2dc1a0ab8964a70b9de95584b445f4040a976592c8b8cb01260b
python -I -B -X utf8 tools/logs-memory/check_file.py evals/logs-memory/fixtures/changed.txt --sha256 60c530ea7ffc2dc1a0ab8964a70b9de95584b445f4040a976592c8b8cb01260b
python -I -B -X utf8 tools/logs-memory/check_file.py evals/logs-memory/fixtures/absent.txt
python -I -B -X utf8 tools/logs-memory/check_file.py evals/logs-memory/fixtures/note.txt
```

| 输入 | 实测退出码 | `status` | `actual_sha256` |
| --- | ---: | --- | --- |
| 原件与完整摘要 | 0 | `match` | `60c530ea7ffc2dc1a0ab8964a70b9de95584b445f4040a976592c8b8cb01260b` |
| 一字节变体与原摘要 | 1 | `mismatch` | `bdfb75794b59a87807b05722bcdbd7dfdb2dfebc18b0d83af4963c37a5302133` |
| 指定文件不存在，未给摘要 | 1 | `missing` | `null` |
| 原件但未给摘要 | 1 | `no_baseline` | 与首行相同，只有本次测量 |

## 复跑异常对照

```text
python -I -B -X utf8 evals/logs-memory/test_check_file.py
```

[测试脚本](test_check_file.py)按例在本目录下建临时副本，结束后清理。需目录可写、Python 3.11 或更新版本，以及[说明](../../tools/logs-memory/README.md)所列两个程序文件。工具本身只读取明确点名的普通文件，计算整份字节摘要，不能代替阅读正文。

2026-12-27 在 Windows、Python 3.12.7 上实跑 12 项，12 项通过，0 项跳过。

- 英文字母大写、小写及混合写法得到同一结果。空值、短摘要、63 位、65 位、非十六进制、全角数字、末尾空白和重复参数均退出 2，标准输出为空。
- 指定路径缺件时不会另找同名副本。独占锁定合成文件时得到 `unreadable`，退出 1，解除锁定后同一份文件得到 `match`。独占锁测试只在 Windows 上执行。
- 上级路径、绝对路径、设备、硬链接与指向目录外的 Windows 目录联接均被拒绝。依赖缺失或临时副本多一个换行时退出 2，不会搜索同名模块。对照原件及工具摘要前后不变。首次运行有一项提示措辞断言未通过，已明确标出缺失的依赖后复测。
- 其他平台的权限与符号链接行为未实测。出现 `skipped` 时要另列原因。无可用依赖时，可按工具说明核对已有系统工具输出。不能确认读取授权时保留未核。

## 为什么只加这个入口

现有 `source_diff.py` 能核对外部来源快照的副本。将一条普通本地记录传入它的快照命令，不给 `observed_at` 会退出 2。即使有记录时间、原号、路径、版本和正确摘要，也会因缺来源键退出 1，同时单行 `local_check=verified`。其内部文件校验函数可直接复用。新入口只补命令参数校验、摘要大小写处理和结果区分，不要求给普通文件补造来源或时点。

既有工作区账本在独立合成副本中能处理角色、顺序和工件引用。保持记录不变，只改附件一个字节或拿掉附件，三次构建都退出 0，账本状态和看板版本相同。该现象说明为何还需对照当前字节。两个记录共同引用同一背景文件、正文提到旧判断等情形，需要回到具体材料判断用途。

时间字段留给原记录。只有对象和时间含义一致、精度可比、时区明确可换算时才比较先后。跨时区同一采集时刻可写作 `2030-02-04T13:05:00+08:00` 或 `2030-02-04T14:05:00+09:00`。只写日期、缺失时区或误把采集时间当事件时间时，相关先后关系保留未知。单文件入口不对时间、署名或业务状态作判断。
