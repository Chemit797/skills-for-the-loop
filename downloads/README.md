# 下载与校验 · 2026-12-28

[完整 ZIP](https://raw.githubusercontent.com/Chemit797/skills-for-the-loop/main/downloads/skills-for-the-loop-2026-12-28.zip) · [逐件清单](https://raw.githubusercontent.com/Chemit797/skills-for-the-loop/main/downloads/skills-for-the-loop-2026-12-28.manifest.json) · [校验器](https://raw.githubusercontent.com/Chemit797/skills-for-the-loop/main/downloads/verify_library.py) · [文件摘要](SHA256SUMS)

只阅读时下载 ZIP 即可。要复核版本，下载上面前三件到同一个目录。先核对校验器来源和内容，再运行。请使用这里的 ZIP，GitHub 自动打包的源码目录还含维护文件。解压目录应为全新的空目录，旧版与个人材料留在别处。

## 核对下载包

在下载目录运行以下命令。适用 Python 3.11 或更新版本，仅需标准库。若已解压，请跳过第一行，并按实际路径调整 `--folder`。参数指定的目录应直接含有 `START.md` 和四个模块，完整清点需要读取其中的全部文件。

```sh
python -I -B -X utf8 -m zipfile -e skills-for-the-loop-2026-12-28.zip unpacked
python -I -B -X utf8 verify_library.py --folder unpacked/skills-for-the-loop --manifest skills-for-the-loop-2026-12-28.manifest.json --archive skills-for-the-loop-2026-12-28.zip --manifest-sha256 19b5c2fc8dbdab0169e234318e630d9a1c714712a38dc32a18567017d6d0035d
```

ZIP 的 SHA-256 为 `d19e5fc865567c9545c949a118eddc3e7ba8a0a4ac61a955e1588b2ce6c9f473`。清单列出 162 件。预期退出 0，`issues` 为空，`matched` 与 `archive.matched` 均为 162。退出 1 表示检测到差异，退出 2 请检查输入、权限、路径和格式。若只核解压目录，可省略 `--archive`。从同一地点取得的文件与摘要只能证明一致性，独立确认来源需另有可信记录。

## 复跑异常测试

将[测试程序](test_library.py)放在校验器同级的可写目录，保留上一步的解压目录。仅在临时目录构造副本。预期 `passed` 为 38，`unchanged` 为 `true`。用例包括只改清单、缺件、同名错版、许可附件丢失及旧看板替换。

```sh
python -I -B -X utf8 test_library.py --verifier verify_library.py --folder unpacked/skills-for-the-loop --manifest skills-for-the-loop-2026-12-28.manifest.json
```

[四个模块的复跑结果](../VALIDATION.md) · [图标来源与许可](../NOTICE.md) · [返回使用指南](../README.md)
