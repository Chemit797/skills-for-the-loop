"""核对四模块离线库的外置清单、指定解压目录及可选 ZIP。只读，不执行包内程序。"""

import argparse
from collections import Counter
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path, PureWindowsPath
import posixpath
import re
import stat
import sys
from unicodedata import normalize
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile
from zlib import error as CompressionError


# 固定 2026-12-28 四个公开模块的相对路径和内容。模块外新增件由另交的清单限定。
MODULES = {
    "information": (38, "7d35fe355e577c3d6da08e7ca958279f11f305e4a7d168d026b1f57f03ff958b"),
    "logs-memory": (25, "7b390710673b39ba725d86fc57174acecef44625628217ec03726673fd24791a"),
    "phase3": (34, "807aded28045330bb9acfb85dd6751316c84551c2d5fd9883a73758d0b0594f4"),
    "phase4": (43, "d966a85e768f92779d5d88a902fdaa62364210ca1c17c682361ccf3b9cc75044"),
}
NOTICES = {
    "LICENSE": "a2c97551c5e0a6e0d40247862404a6c04f83442869195ee8d0e4dd15368f0ed9",
    "LUCIDE-LICENSE.txt": "1e7290b35280a048667bbf0ebabac1c7fd52a75300e8b2946ac165715997f2bc",
    "FEATHER-LICENSE.txt": "308028e93fcf84972523cdf6e616f73168546b4953895f516d01287f16fe7bee",
    "NOTICE.md": "3dd4c8d413f499017eb8b6503a73ccd2b2df4e77a4bcc5c049cc6a4381f6ed10"
}
COMMON = {
    "tools/source_diff.py": ("08c0e6b870c01c6486348dafab87e5c6102fbc755c49ceba99c317ee9f3ab7ae",
                             ("information", "logs-memory", "phase4")),
    "templates/source-record.md": ("6a2c4086958fed73ea8b114b9ba62a0681e37d56e927e748e3bf8233f9a5b4af",
                                   ("information", "logs-memory")),
    "tools/README.md": ("77aa5024e800720257720ded8b2b7d2f416faf45da74cbae4c2cc2f01a695f7d",
                        ("information", "logs-memory")),
}
SNAPSHOTS = ("evals/source_diff/before.json", "evals/source_diff/after.json",
             "examples/harbor/first.json", "examples/harbor/revisit.json")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(raw):
    return sha256(raw).hexdigest()


def valid_hash(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-fA-F]{64}", value)


def unique(pairs):
    require(len(pairs) == len(dict(pairs)), "JSON 重名字段")
    return dict(pairs)


def parse(raw):
    def invalid(_):
        raise ValueError("JSON 数值无效")
    return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique, parse_constant=invalid)


def relative(key):
    if not isinstance(key, str) or not key or not key.isprintable() or re.search(r'[\\:*?"<>|]', key):
        return False
    for part in key.split("/"):
        if not part or part.endswith((".", " ")):
            return False
        if (os.path.isreserved(part) if hasattr(os.path, "isreserved") else PureWindowsPath(part).is_reserved()):
            return False
    return True


def paths(items):
    # 同时核目录分段。A/x 与 a/y 在大小写不敏感的目录会合并。
    files, dirs = set(), {}
    for key in items:
        require(relative(key), "范围外或非法路径")
        pieces = key.split("/")
        for i in range(1, len(pieces)+1):
            name = "/".join(pieces[:i])
            norm = normalize("NFC", name).casefold()
            require(norm not in files, "文件重复或与目录冲突")
            if i < len(pieces):
                require(dirs.setdefault(norm, name) == name, "目录拼写冲突")
            else:
                require(norm not in dirs, "文件与目录冲突")
                files.add(norm)
    return set(dirs.values())


def info(p):
    s = p.lstat()
    require(not stat.S_ISLNK(s.st_mode) and not getattr(s, "st_file_attributes", 0)
            & stat.FILE_ATTRIBUTE_REPARSE_POINT, "拒绝链接或重解析点")
    require(stat.S_ISDIR(s.st_mode) or stat.S_ISREG(s.st_mode) and s.st_nlink == 1,
            "只接受目录与独立普通文件")
    return s


def local(p, directory=False):
    p = p.absolute()
    require(not p.anchor.startswith("\\\\") and ".." not in p.parts, "请给本地路径，不使用上级跳转")
    for parent in reversed(p.parents):
        require(stat.S_ISDIR(info(parent).st_mode), "上级目录无效")
    require(stat.S_ISDIR(info(p).st_mode) == directory, "输入类型不符")
    return p


def tree(root):
    found, dirs, stack = {}, set(), [root]
    while stack:
        for p in stack.pop().iterdir():
            rel = p.relative_to(root).as_posix()
            check = info(p)
            if stat.S_ISDIR(check.st_mode):
                dirs.add(rel)
                stack.append(p)
            else:
                found[rel] = p
    paths(found)
    return found, dirs


def archive(path, manifest, expected, issues):
    require(manifest.get("archive") == path.name and type(manifest.get("bytes")) is int
            and valid_hash(manifest.get("sha256")), "缺 ZIP 版本信息或文件名不符")
    root = manifest.get("root")
    require(root == "" or relative(root) and "/" not in root, "需要明示 ZIP 顶层目录名或空串")
    prefix = root + "/" if root else ""
    raw = local(path).read_bytes()
    if len(raw) != manifest["bytes"] or digest(raw) != manifest["sha256"].lower():
        issues.append(["archive_version", path.name])
        return {"archive_digest_match": False, "matched": 0}
    with ZipFile(BytesIO(raw)) as z:
        names = z.namelist()
        paths(names)
        index = {prefix+k:k for k in expected}
        for k in sorted(index.keys() - set(names)):
            issues.append(["archive_missing", k])
        for k in sorted(set(names) - index.keys()):
            issues.append(["archive_extra", k])
        matched = 0
        for entry in z.infolist():
            k = entry.filename
            require(k == entry.orig_filename and not entry.is_dir() and not entry.flag_bits & 1
                    and entry.compress_type in (ZIP_STORED, ZIP_DEFLATED)
                    and not entry.external_attr & stat.FILE_ATTRIBUTE_REPARSE_POINT
                    and stat.S_IFMT(entry.external_attr >> 16) in (0,stat.S_IFREG), "不支持该 ZIP 成员类型")
            if k in index:
                size, sha = expected[index[k]]
                if entry.file_size != size or digest(z.read(entry)) != sha:
                    issues.append(["archive_content", k])
                else:
                    matched += 1
        return {"archive_digest_match": True, "members": len(names), "matched": matched}


def module_checks(name, data, hashes, issues, tables):
    prefix = name + "/"
    rels = sorted(k[len(prefix):] for k in data if k.startswith(prefix))
    fingerprint = digest("".join(f"{k} {hashes[prefix+k]}\n" for k in rels).encode())
    if (len(rels),fingerprint) != MODULES[name]:
        issues.append(["module_version", name])
    stats = dict(files=len(rels), content_sha256=fingerprint)
    key = prefix + "catalog.json"
    if key not in data:
        issues.append(["missing_catalog", key])
        return stats
    try:
        cat = parse(data[key])
        assets = {r["id"]:r for r in cat["assets"]}
        external = {r["name"]:r for r in cat["external"]}
        require(len(assets) == len(cat["assets"]) and len(external) == len(cat["external"]), "目录重号")
        require(all(row["asset"] in assets for row in cat["actions"]), "动作引用")
        require(all(e["included"] is False and e["required"] is False and e["fallback"]
                    for e in external.values()), "可选依赖")
        checks = cat["checks"]
        tables["modules"][(name,)] = dict(name=cat["module"], release=cat["release"], entry=prefix+"START.md",
                                         catalog=key, checks=prefix+checks["guide"])
        for e in external.values():
            tables["external"][(name, e["name"])] = e
        for r in cat["actions"]:
            tables["actions"][(name, r["id"])] = dict(
                display_name=r["name"], disposition=r["decision"], asset=r["asset"],
                asset_refs=[prefix+assets[r["asset"]]["path"]], action=r["action"], limits=r["limits"],
                evidence_basis=r.get("basis"))
        targets = [checks["guide"], *checks["scripts"]]
        targets.extend(checks[k] for k in ("report","observed") if k in checks)
        for example in cat["examples"]:
            targets.extend([example["request"], *example["deliveries"]])
        runtime, bundled = {}, []
        for ident, a in assets.items():
            asset = {k:a[k] for k in ("name", "kind", "status", "request", "skip", "depends_on", "optional", "limits")}
            asset.update(path=prefix+a["path"], runtime=a.get("runtime"),
                         bundled_files=[prefix+k for k in a.get("bundled_files", [])],
                         tested_scope=a.get("tested", a.get("test")))
            tables["assets"][(name, ident)] = asset
            targets.append(a["path"])
            if "guide" in a:
                targets.append(a["guide"])
            for file in a.get("bundled_files", []):
                bundled.append(file)
                if prefix + file not in data:
                    issues.append(["bundled_file", prefix + file])
            required = set(a["depends_on"])
            if not required <= set(assets) | {"Python >= 3.11 标准库"}:
                issues.append(["depends_on", key, ident])
            if not set(a["optional"]) <= set(assets) | set(external):
                issues.append(["optional", key, ident])
            if a["kind"] == "tool":
                value = a.get("runtime") or next((v for v in required if v.startswith("Python")), "")
                runtime[ident] = value
                if value not in ("Python >= 3.11 标准库", "Python 3.11+ 标准库", "Python 3.11+，仅标准库"):
                    issues.append(["runtime", key, ident])
        for target in targets:
            if not relative(target) or prefix + target not in data:
                issues.append(["catalog_target", key, target])
        stats.update(assets=len(assets), optional_external=sorted(external), runtime=runtime, bundled=bundled)
    except (ValueError, KeyError, TypeError, AttributeError):
        issues.append(["catalog_format", key])
    return stats


def root_catalog(data, tables, issues):
    key = "catalog.json"
    sizes = {}
    try:
        cat = parse(data[key])
        require(cat["schema_version"] == "1.0", "根目录版本")
        for table, fields in (("modules", ("id",)), ("actions", ("module", "id")),
                              ("assets", ("module", "id")), ("external", ("module", "name"))):
            rows = cat[table]
            sizes[table] = len(rows)
            actual = {tuple(r[f] for f in fields):r for r in rows}
            expected = tables[table]
            if len(actual) != len(rows):
                issues.append(["catalog_duplicate", table])
            for pair in sorted(expected.keys() ^ actual.keys()):
                issues.append(["catalog_key", table, *pair])
            for pair in sorted(expected.keys() & actual.keys()):
                row = actual[pair]
                for field, value in expected[pair].items():
                    if field not in row or json.dumps(row[field], sort_keys=True) != json.dumps(value, sort_keys=True):
                        issues.append(["catalog_field", table, *pair, field])
        # 原始动作名来自核准总目录。独立模块只有显示名，不能用显示名覆盖原名。
        labels = {r["id"]:r["original_name"] for r in cat["actions"]}
        if digest(json.dumps(labels, sort_keys=True).encode()) != "d20284534f435992c8e97d629f56e9ca58e2c803af84e3ec9eacbf36d5863dbb":
            issues.append(["original_names", key])
        if not all("cost" in r for r in cat["actions"]):
            issues.append(["missing_cost_field", key])
    except (ValueError, KeyError, TypeError, AttributeError):
        issues.append(["catalog_format", key])
    return sizes


def links(data, hashes, issues):
    total, snapshots, starts = 0, 0, []
    for path, raw in data.items():
        if not path.endswith(".md"):
            continue
        try:
            content = raw.decode("utf-8-sig")
        except UnicodeError:
            issues.append(["text_encoding", path])
            continue
        for dest in re.findall(r"\]\(([^)]+)\)", content):
            target = dest.split("#",1)[0]
            if not target or re.match(r"^https?://", target):
                continue
            resolved = posixpath.normpath(posixpath.join(posixpath.dirname(path), target))
            total += 1
            if path == "START.md":
                starts.append(resolved)
            if resolved not in data:
                issues.append(["link", path, resolved])
    if Counter(starts) != Counter(name + "/START.md" for name in MODULES):
        issues.append(["entry", "START.md"])
    for rel in SNAPSHOTS:
        path = "information/" + rel
        try:
            rows = parse(data[path])["rows"]
            for i, row in enumerate(rows, 1):
                if "local" not in row:
                    continue
                snapshots += 1
                target = posixpath.dirname(path) + "/" + row["local"]
                if not relative(row["local"]) or target not in hashes or hashes[target] != row["sha256"]:
                    issues.append(["snapshot_local", path, i, target])
        except (KeyError, TypeError, ValueError):
            issues.append(["snapshot_format", path])
    if snapshots != 14:
        issues.append(["snapshot_count", "information"])
    return dict(markdown_links=total, snapshot_references=snapshots)


def verify(args):
    raw = local(args.manifest).read_bytes()
    pin = args.manifest_sha256
    require(pin is None or valid_hash(pin) and digest(raw) == pin.lower(), "外置清单与指定版本不符")
    doc = parse(raw)
    require(isinstance(doc, dict) and isinstance(doc.get("files"), list) and doc["files"], "缺有效文件清单")
    rows = doc["files"]
    require(all(isinstance(r, dict) and type(r.get("bytes")) is int and r["bytes"] >= 0
                and valid_hash(r.get("sha256")) and relative(r.get("path")) for r in rows), "清单条目无效")
    folders = paths(r["path"] for r in rows)
    expected = {r["path"]:(r["bytes"],r["sha256"].lower()) for r in rows}
    if "count" in doc:
        require(type(doc["count"]) is int and doc["count"] == len(rows), "清单数量不符")
    if "unpackedBytes" in doc:
        require(type(doc["unpackedBytes"]) is int and doc["unpackedBytes"] == sum(n for n,_ in expected.values()),
                "清单展开字节不符")
    root = local(args.folder, directory=True)
    found, actual_dirs = tree(root)
    issues = []
    for code, keys in (("missing", expected.keys() - found.keys()), ("extra", found.keys() - expected.keys()),
                       ("extra_directory", actual_dirs - folders)):
        issues.extend([code, k] for k in sorted(keys))
    data, hashes, matched = {}, {}, 0
    # 只读取在授权清单中、且相对路径精确相同的文件。未列文件仅报告路径。
    for key in sorted(expected.keys() & found.keys()):
        try:
            data[key] = read = found[key].read_bytes()
        except OSError:
            issues.append(["unreadable", key])
            continue
        hashes[key] = digest(read)
        if (len(read),hashes[key]) != expected[key]:
            issues.append(["content", key])
        else:
            matched += 1
    for key in ("START.md", "catalog.json"):
        if key not in data:
            issues.append(["missing_root", key])
    for key, value in NOTICES.items():
        if hashes.get(key) != value:
            issues.append(["notice_version", key])
    for rel, (sha, names) in COMMON.items():
        for name in names:
            path = name + "/" + rel
            if hashes.get(path) != sha:
                issues.append(["shared_version", path])
    tables = {k:{} for k in ("modules", "actions", "assets", "external")}
    modules = {n:module_checks(n, data, hashes, issues, tables) for n in MODULES}
    sizes = root_catalog(data, tables, issues)
    refs = links(data, hashes, issues)
    zipped = archive(args.archive, doc, expected, issues) if args.archive is not None else None
    basis = "另已核对指定的清单摘要" if pin else "仅比对所给清单和固定模块基线，未提供独立清单摘要"
    return dict(manifest_sha256=digest(raw), pin_checked=pin is not None, basis=basis, listed=len(rows),
                received=len(found), compared=len(data), matched=matched, archive=zipped,
                modules=modules, catalog=sizes, references=refs, issues=issues)


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("--manifest", required=True, type=Path, help="外置清单")
    cli.add_argument("--folder", required=True, type=Path, help="已授权盘点的原样解压目录")
    cli.add_argument("--archive", type=Path, help="另核原版 ZIP")
    cli.add_argument("--manifest-sha256", help="独立取得的清单 SHA-256")
    args = cli.parse_args()
    if sys.version_info < (3, 11):
        cli.error("需要 Python 3.11 或更新版本")
    try:
        result = verify(args)
        output = json.dumps(result, ensure_ascii=False)
        output.encode("utf-8")
    except (OSError, BadZipFile, CompressionError, EOFError, RuntimeError, UnicodeError, json.JSONDecodeError):
        cli.error("文件或目录不可读、清单或 ZIP 格式无效")
    except ValueError as exc:
        cli.error(str(exc))
    print(output)
    return int(bool(result["issues"]))


if __name__ == "__main__":
    raise SystemExit(main())
