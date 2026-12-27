"""只读核对一个本地文件和可选的 SHA-256。路径相对当前授权目录。"""

import argparse
import hashlib
import json
from pathlib import Path
import re
import runpy
import stat


# 直接复用已核版本的路径检查和逐字节摘要，拒绝误加载同名文件。
SOURCE_SHA256 = "08c0e6b870c01c6486348dafab87e5c6102fbc755c49ceba99c317ee9f3ab7ae"
STATUS = {"verified": "match", "mismatch": "mismatch", "broken": "missing",
          "no_digest": "no_baseline", "unreadable": "unreadable"}


def load_verifier():
    root = Path(__file__).resolve().parents[1]
    source = root / "source_diff.py"
    info = source.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or hashlib.sha256(source.read_bytes()).hexdigest() != SOURCE_SHA256):
        raise ValueError("核对依赖不符")
    return runpy.run_path(str(source))["verify"]


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("file", help="相对文件路径，用 / 分隔")
    cli.add_argument("--sha256", action="append", metavar="HEX", help="已声明的完整 SHA-256，最多一份")
    args = cli.parse_args()
    expected = None
    if args.sha256:
        if len(args.sha256) != 1 or not re.fullmatch(r"[0-9a-fA-F]{64}", args.sha256[0]):
            cli.error("--sha256 只能提供一个 64 位十六进制值")
        expected = args.sha256[0].lower()
    try:
        verify = load_verifier()
    except (OSError, ValueError, RuntimeError):
        cli.error("依赖 tools/source_diff.py 缺失、不可读或版本不符，未核文件")
    state, actual = verify(Path.cwd(), args.file, expected, True)
    if state not in STATUS:
        cli.error("仅支持授权目录内的相对路径和独立普通文件，拒绝链接、设备或越界路径")
    print(json.dumps({"file": args.file, "status": STATUS[state], "expected_sha256": expected,
                      "actual_sha256": actual}, ensure_ascii=False))
    return 0 if state == "verified" else 1


if __name__ == "__main__":
    raise SystemExit(main())
