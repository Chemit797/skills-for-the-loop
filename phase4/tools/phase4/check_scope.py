"""只读核对授权清单中的普通文件，或对照看板实际收录的记录。"""

import argparse
from collections import Counter
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import runpy
import stat
from types import SimpleNamespace


SOURCE = "08c0e6b870c01c6486348dafab87e5c6102fbc755c49ceba99c317ee9f3ab7ae"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def verifier():
    path = Path(__file__).resolve().parents[1] / "source_diff.py"
    s = path.lstat()
    require(stat.S_ISREG(s.st_mode) and s.st_nlink == 1
            and not getattr(s, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            and hashlib.sha256(path.read_bytes()).hexdigest() == SOURCE, "依赖版本不符")
    return SimpleNamespace(**runpy.run_path(str(path)))


def local(lib, root, name):
    require(lib.local_path(name), "需要授权根内的相对文件路径，用 / 分隔")
    p = lib.safe_file(root, name.split("/"))
    require(p.resolve(strict=True).relative_to(root).as_posix() == name, "请使用精确路径和大小写")
    return p


def manifest(lib, root, name, mode):
    doc = json.loads(local(lib, root, name).read_text("utf-8-sig"), object_pairs_hook=lib.unique_fields)
    key = "files" if mode == "files" else "records"
    require(isinstance(doc, dict) and set(doc) == {key} and isinstance(doc[key], list),
            f"需要只含 {key} 数组的对象")
    seen = set()
    for i, row in enumerate(doc[key], 1):
        where = f"{key} 第 {i} 项"
        require(isinstance(row, dict) and lib.local_path(row.get("path")), where + " 路径非法")
        path = row["path"].casefold()
        require(path not in seen, where + " 路径重复")
        seen.add(path)
        if mode == "files":
            n, sha = row.get("bytes"), row.get("sha256")
            require(set(row) <= {"path", "bytes", "sha256"}
                    and (n is None or type(n) is int and n >= 0)
                    and (sha is None or isinstance(sha, str) and re.fullmatch("[0-9a-fA-F]{64}", sha)),
                    where + " 仅支持路径、非负整数字节数及完整 SHA-256")
        else:
            require(set(row) == {"path", "id"} and path.endswith(".md") and lib.text(row["id"]),
                    where + " 需要 .md 路径和记录编号")
    return doc[key]


def check_files(lib, root, rows):
    items = []
    for row in rows:
        name, n, sha = row["path"], row.get("bytes"), row.get("sha256")
        size = digest = None
        try:
            p = local(lib, root, name)
            size = p.stat().st_size
            status, digest = lib.verify(root, name, sha.lower() if sha else None, True)
        except (FileNotFoundError, NotADirectoryError):
            status = "broken"
        except (OSError, RuntimeError):
            status = "unreadable"
        require(status != "unsafe", "拒绝链接、设备或越界路径")
        size_ok = None if size is None or n is None else size == n
        sha_ok = None if digest is None or sha is None else status == "verified"
        if status == "broken":
            result = "missing"
        elif status == "unreadable":
            result = "unreadable"
        elif size_ok is False or sha_ok is False:
            result = "mismatch"
        elif size_ok is None or sha_ok is None:
            result = "no_baseline"
        else:
            result = "match"
        items.append(dict(path=name, status=result, actual_bytes=size, actual_sha256=digest,
                          bytes_match=size_ok, sha256_match=sha_ok))
    matched = sum(x["status"] == "match" for x in items)
    return dict(listed=len(rows), read=sum(x["actual_sha256"] is not None for x in items),
                compared=sum(None not in (x["bytes_match"], x["sha256_match"]) for x in items),
                matched=matched, items=items), bool(rows) and matched == len(rows)


class Embedded(HTMLParser):
    """限生成器的内嵌 JSON。忽略其余元素，不加载链接或执行脚本。"""
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.parts = None
        self.inside = False

    def handle_starttag(self, tag, attrs):
        if tag == "script" and ("id", "files") in attrs:
            require(self.parts is None and len(attrs) == len(dict(attrs))
                    and dict(attrs).get("type") == "application/json", "记录脚本重复或类型不符")
            self.parts, self.inside = [], True

    def handle_data(self, data):
        if self.inside:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if tag == "script":
            self.inside = False


def extract(lib, page):
    parser = Embedded()
    parser.feed(page)
    parser.close()
    require(parser.parts and not parser.inside, "缺完整的 script#files")
    data = json.loads("".join(parser.parts), object_pairs_hook=lib.unique_fields)
    require(isinstance(data, dict) and isinstance(data.get("records"), list), "缺 records 集合")
    issues = data.get("issues")
    require("issues" not in data or isinstance(issues, list) and all(isinstance(s, str) for s in issues),
            "issues 格式无效")
    for r in data["records"]:
        require(isinstance(r, dict) and {"id", "path", "section", "body"} <= set(r)
                and lib.text(r["id"]) and lib.local_path(r["path"])
                and all(isinstance(v, bool if k == "invalid" else str) for k, v in r.items()),
                "内嵌记录格式无效")
    return data["records"], issues


def original(lib, root, name):
    # 对齐 work.py 的纯文本格式。保留全部表头，按生成器约定处理换行和正文首尾空白。
    try:
        text = local(lib, root, name).read_text("utf-8-sig")
    except (FileNotFoundError, NotADirectoryError):
        return "missing", None
    except (OSError, UnicodeError, RuntimeError):
        return "unreadable", None
    meta, sep, body = text[4:].partition("\n---\n")
    fields = {}
    if not text.startswith("---\n") or not sep:
        return "malformed", None
    for line in meta.splitlines():
        key, sep, value = line.partition(":")
        key = key.strip()
        if not key or not sep or key in fields or key in {"section", "path", "body", "invalid"}:
            return "malformed", None
        fields[key] = value.strip()
    fields.update(section=name.split("/")[0], path=name, body=body.strip())
    return "read", fields


def absence(row, issues):
    # 仅识别当前生成器的显式诊断。编号隔离无法证明某个具体路径曾被扫描。
    for i, issue in enumerate(issues, 1):
        path, sep, reason = issue.replace("\\", "/").partition(" · ")
        if sep and path == row["path"] and reason in {
            "ID 与文件名不符", "缺少 --- 文件头，原始材料可放在 附件/ 中", "文件头缺少结束线",
            "文件头字段缺失或重复", "未登记成员", "缺 id", "缺 title", "缺 date", "缺 round", "缺 owner"
        }:
            return "excluded", i
        prefix = "重复 ID，已隔离两份记录："
        if issue.startswith(prefix) and issue[len(prefix):].casefold() == row["id"].casefold():
            return "id_isolated", i
    return "unlisted", None


def repeated(names):
    return sorted(k for k, count in Counter(s.casefold() for s in names).items() if count > 1)


def check_board(lib, root, rows, page):
    records, issues = extract(lib, local(lib, root, page).read_text("utf-8-sig"))
    expected = {(r["path"], r["id"]) for r in rows}
    counts = Counter(r["id"] for r in records)
    actual, lookup = [], {}
    for r in records:
        key = r["path"], r["id"]
        lookup.setdefault(key, []).append(r)
        refs = r.get("refs", "").split()
        actual.append(dict(path=r["path"], id=r["id"], unexpected=key not in expected,
                           state=r.get("state"), invalid=r.get("invalid", False), refs=refs,
                           broken_refs=[ref for ref in refs if counts[ref] != 1]))
    items = []
    for row in rows:
        status, src = original(lib, root, row["path"])
        if src is not None and src.get("id") != row["id"]:
            status = "id_mismatch"
        found = lookup.get((row["path"], row["id"]), [])
        diag = diff = None
        if not found:
            presence, diag = absence(row, issues or [])
        elif len(found) > 1:
            presence = "ambiguous"
        else:
            presence = "present"
            if src is not None:
                view = found[0]
                diff = sorted(k for k in (src.keys() | view.keys()) - {"invalid"} if src.get(k) != view.get(k))
        items.append(dict(**row, source_status=status, presence=presence, diagnostic=diag, diff_fields=diff))
    duplicate_ids = dict(expected=repeated(r["id"] for r in rows), actual=repeated(r["id"] for r in records))
    duplicate_paths = repeated(r["path"] for r in records)
    matched = sum(x["diff_fields"] == [] for x in items)
    ok = (bool(rows) and matched == len(rows) == len(records) and issues == []
          and not any(duplicate_ids.values()) and not duplicate_paths
          and not any(r["invalid"] or r["state"] in ("待核", "草稿") or r["broken_refs"] for r in actual))
    return dict(listed=len(rows), received=len(records), compared=sum(r["diff_fields"] is not None for r in items),
                matched=matched, issue_count=None if issues is None else len(issues),
                duplicate_ids=duplicate_ids, duplicate_paths=duplicate_paths,
                items=items, actual=actual), ok


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("mode", choices=["files", "board"])
    cli.add_argument("manifest", help="授权根内的清单 JSON")
    cli.add_argument("page", nargs="?", help="仅 board 需要，明确指定本地页面")
    args = cli.parse_args()
    if (args.mode == "board") != bool(args.page):
        cli.error("仅 board 需要指定页面")
    try:
        lib = verifier()
    except (OSError, ValueError, RuntimeError):
        cli.error("依赖 tools/source_diff.py 缺失、不可读或版本不符，未核输入")
    try:
        root = Path.cwd()
        require(not root.anchor.startswith("\\\\"), "需要本地目录")
        root = root.resolve(strict=True)
        rows = manifest(lib, root, args.manifest, args.mode)
        result, ok = (check_files(lib, root, rows) if args.mode == "files"
                      else check_board(lib, root, rows, args.page))
        output = json.dumps(dict(mode=args.mode, **result), ensure_ascii=False)
        output.encode("utf-8")
    except (OSError, RuntimeError, UnicodeError):
        cli.error("授权根、清单或页面不存在、不可读或解析失败")
    except ValueError as exc:
        cli.error(str(exc))
    print(output)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
