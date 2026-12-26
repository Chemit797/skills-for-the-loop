"""比较明示的离线来源快照。只输出清单、回执和固定树的差异。"""

import argparse
from collections import defaultdict
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import sys
from urllib.parse import urlsplit


FIELDS = set("table id repo url status missing_item version path sha256 local tree registered_path".split())
STATES = {"listed", "ok", "unreachable", "missing", "unobserved"}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def unique_fields(pairs):
    require(len(pairs) == len(dict(pairs)), "JSON 对象有重名字段")
    return dict(pairs)


def text(value):
    return (isinstance(value, str) and value.isprintable() and value.strip() == value and bool(value))


def repo_path(value):
    return (text(value) and "\\" not in value and not re.match(r"^[A-Za-z]:", value)
            and all(part not in ("", ".", "..") for part in value.split("/")))


def safe_file(root, parts):
    """静态本地目录。先逐段拒绝链接和 Windows 重解析点，再打开普通文件。"""
    require(not root.anchor.startswith("\\\\"), "需要本地目录")
    current = root
    for part in parts:
        current = current / part
        info = current.lstat()
        require(not stat.S_ISLNK(info.st_mode) and
                not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT,
                "拒绝链接或重解析点")
    require(parts and stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "需要单独的普通文件")
    require(current.resolve(strict=True).is_relative_to(root), "文件越界")
    return current


def load_snapshot(arg):
    # 限定为工作目录下明确点名的文件，不接受设备名、网络位置、父路径或通配符。
    require(local_path(Path(arg).as_posix()), "请从样包根目录传入相对文件名")
    path = safe_file(Path.cwd(), Path(arg).parts)
    data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_fields)
    require(isinstance(data, dict) and set(data) <= {"observed_at", "complete", "rows"},
            "快照字段错误")
    require(isinstance(data.get("rows"), list), "缺少 rows 数组")
    require("complete" not in data or type(data["complete"]) is bool, "complete 须为布尔值")
    stamp = data.get("observed_at")
    require(text(stamp) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)", stamp),
            "需要带时区和秒的 observed_at")
    if not stamp.endswith("Z"):
        # fromisoformat 会将 +08:60 归一为 +09:00，须先检查原始偏移。
        hours, minutes = map(int, stamp[-5:].split(":"))
        require(hours < 24 and minutes < 60, "observed_at 时区偏移超出范围")
    try:
        when = datetime.fromisoformat(stamp)
    except ValueError:
        raise ValueError("observed_at 日期或时间无效") from None
    return path.parent, data, when


def local_path(name):
    def reserved(part):
        if hasattr(os.path, "isreserved"):
            return os.path.isreserved(part)
        return PureWindowsPath(part).is_reserved()

    return (repo_path(name) and not re.search(r'[:*?"<>|]', name)
            and all(not p.endswith((".", " ")) and not reserved(p)
                    for p in name.split("/")))


def verify(root, name, expected, enabled):
    if not local_path(name):
        return "unsafe", None
    if not enabled:
        return "unchecked", None
    try:
        file = safe_file(root, name.split("/"))
        with file.open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
    except ValueError:
        return "unsafe", None
    except (FileNotFoundError, NotADirectoryError):
        return "broken", None
    except (OSError, RuntimeError):
        return "unreadable", None
    if not expected:
        return "no_digest", actual
    return ("verified" if actual == expected else "mismatch"), actual


def source(row):
    repo, url = row.get("repo"), row.get("url")
    require(not (repo and url), "repo 和 url 只能选一个")
    if repo:
        require(re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", repo) and repo_path(repo),
                "repo 应为 GitHub 的 owner/repo")
        return repo.lower()
    if url:
        try:
            parsed = urlsplit(url)
            _ = parsed.port  # 触发标准库的端口格式和范围检查。
            valid = (parsed.scheme in {"http", "https"} and parsed.hostname and
                     parsed.username is None and "\\" not in url and " " not in url)
        except ValueError:
            valid = False
        require(valid, "需要已脱敏的 HTTP(S) 绝对 URL")
        return url  # 保留用户给定的规范串，不跟随重定向或猜测别名。
    return None


def parse_row(raw, root, ref, verify_local, issues):
    require(isinstance(raw, dict) and set(raw) <= FIELDS, "行字段错误")
    row = dict(raw)
    if type(row.get("id")) is int:
        row["id"] = str(row["id"])
    for field in set(row) - {"tree"}:
        require(text(row[field]), f"{field} 应为非空字符串，未知时省略")
    row["ref"] = ref
    row["key"] = source(row)
    status = row.setdefault("status", "listed")
    require(status in STATES, "未知 status")
    if status == "missing" and "missing_item" not in row:
        issues.append([ref, "missing_detail"])
    require("missing_item" not in row or status == "missing", "missing_item 仅用于 missing")
    for field in ("table", "id", "key"):
        if not row.get(field):
            issues.append([ref, f"missing_{field}"])
    for field in ("path", "registered_path"):
        require(field not in row or repo_path(row[field]), f"{field} 应为完整相对路径")
    if "registered_path" in row:
        row["registered_check"] = "unknown"
    if row.get("version", "").lower() in {"head", "main", "master", "latest"}:
        issues.append([ref, "floating_version"])
        row["unfixed"] = row.pop("version")
    if "tree" in row:
        tree = row["tree"]
        require(isinstance(tree, list) and all(map(repo_path, tree)) and len(set(tree)) == len(tree),
                "tree 须为无重复的完整路径数组")
        require("repo" in row and "version" in row and status == "ok", "tree 需要 repo、固定版本和 ok")
    if {"path", "local", "sha256"} & row.keys():
        for field in ("path", "version", "sha256"):
            if field not in row:
                issues.append([ref, f"missing_{field}"])
        if "sha256" in row:
            if re.fullmatch("[0-9a-fA-F]{64}", row["sha256"]):
                row["sha256"] = row["sha256"].lower()
            else:
                issues.append([ref, "invalid_sha256"])
                del row["sha256"]
        if "local" in row:
            check, actual = verify(root, row["local"], row.get("sha256"), verify_local)
            if check == "unsafe":
                del row["local"]
            row["local_check"] = check
            if actual:
                row["local_sha256"] = actual
            if check not in {"unchecked", "verified", "no_digest"}:
                issues.append([ref, f"local_{check}"])
    return row


def read_inputs(names, verify_local, issues):
    snapshots = []
    prev_time = None
    at_time = {}
    for index, name in enumerate(names, 1):
        where = f"输入 {index}"
        try:
            root, data, when = load_snapshot(name)
            require(not prev_time or when >= prev_time, "快照次序倒置")
            if when != prev_time:
                at_time.clear()
            prev_time = when
            rows, problems, seen = [], [], {}
            for n, raw in enumerate(data["rows"], 1):
                where = f"输入 {index} 第 {n} 行"
                ref = f"{len(snapshots) + 1}.{n}"
                row = parse_row(raw, root, ref, verify_local, problems)
                token = json.dumps(raw, sort_keys=True)
                if token in seen:
                    row["duplicate_of"] = seen[token]
                seen.setdefault(token, ref)
                rows.append(row)
            # 只有同一时点、完全相同的导出（含核副本结果）才折叠。不同表允许同刻并列。
            where = f"输入 {index}"
            identity = json.dumps([data, [(r.get("local_check"), r.get("local_sha256")) for r in rows]],
                                  sort_keys=True)
            if identity in at_time:
                at_time[identity]["inputs"].append(index)
                continue
            tables = {r.get("table") for r in rows}
            for other in at_time.values():
                require(tables and other["rows"] and tables.isdisjoint(r.get("table") for r in other["rows"]),
                        "同一时点同表或空表的导出冲突")
            snapshot = {"observed_at": data["observed_at"], "complete": data.get("complete"),
                        "inputs": [index], "rows": rows}
            issues.extend(problems)
            snapshots.append(snapshot)
            at_time[identity] = snapshot
        except (OSError, UnicodeError, json.JSONDecodeError, RecursionError) as exc:
            raise ValueError(f"{where} 文件不可读或 JSON 无效 ({type(exc).__name__})") from None
        except ValueError as exc:
            raise ValueError(f"{where} {exc}") from None
    return snapshots


def group_snapshot(snapshot, issues):
    groups = defaultdict(list)
    refs = defaultdict(set)
    for row in snapshot["rows"]:
        if row["key"] and "duplicate_of" not in row:
            groups[row["key"]].append(row)
            if "table" in row and "id" in row:
                refs[row["table"], row["id"]].add(row["key"])
    for pair, keys in refs.items():
        if len(keys) > 1:
            issues.append([list(pair), "id_multiple_keys", sorted(keys)])
    return groups


def summary(rows, complete, issues):
    if not rows:
        return {"status": ["not_listed" if complete else "unobserved"], "rows": []}
    states = sorted({r["status"] for r in rows})
    versions = sorted({r["version"] for r in rows if r.get("version")})
    refs = [r["ref"] for r in rows]
    if len(set(states) - {"listed"}) > 1:
        issues.append([refs, "status_conflict"])
    if len(versions) > 1:
        issues.append([refs, "multiple_versions"])
    return {"status": states, "versions": versions, "rows": refs}


def inventory(scans, issues):
    """对照同源同版的路径、回执和固定树。目录里同名的文件不互相覆盖。"""
    trees, buckets, names = {}, defaultdict(list), defaultdict(set)
    bad = set()
    for i, scan in enumerate(scans):
        for key, rows in scan.items():
            for row in rows:
                if not row.get("version"):
                    continue
                version = row["version"]
                if "tree" in row:
                    paths = set(row.pop("tree"))
                    row["tree_size"] = len(paths)
                    previous = trees.setdefault((key, version), paths)
                    if previous != paths:
                        bad.add((key, version))
                        issues.append([row["ref"], "tree_conflict"])
                if row.get("path"):
                    path = row["path"]
                    names[key, version, path.split("/")[-1]].add(path)
                    buckets[key, version, path].append((i, row))
    for (key, version, path), pairs in buckets.items():
        if (key, version) in trees and path not in trees[key, version]:
            issues.append([[r["ref"] for _, r in pairs], "receipt_outside_tree"])
            bad.add((key, version))
    receipts, repeated, by_hash = {}, [], defaultdict(set)
    for (key, version, path), pairs in sorted(buckets.items()):
        hashes = {r["sha256"] for _, r in pairs if "sha256" in r}
        if len(hashes) > 1:
            issues.append([[r["ref"] for _, r in pairs], "digest_conflict"])
            continue
        if (key, version) in bad:
            continue
        eligible = [(i, r) for i, r in pairs if r.get("sha256") and r["status"] in {"ok", "listed"}
                    and r.get("local_check") not in {"mismatch", "unsafe", "broken", "unreadable"}]
        if not eligible:
            continue
        digest = eligible[0][1]["sha256"]
        by_hash[digest].add(key)
        if len(eligible) > 1:
            repeated.append({"rows": [r["ref"] for _, r in eligible],
                             "all_verified": all(r.get("local_check") == "verified" for _, r in eligible)})
        for i, _ in eligible:
            receipts[i, key, version, path] = digest
    same_name = [{"key": k, "version": v, "paths": sorted(paths)}
                 for (k, v, _), paths in sorted(names.items()) if len(paths) > 1]
    cross_key = [{"sha256": h, "keys": sorted(keys)} for h, keys in sorted(by_hash.items()) if len(keys) > 1]
    return bad, receipts, trees, {"same_receipt": repeated, "same_name": same_name, "same_hash_other_keys": cross_key}


def observed_tree(rows, bad):
    candidates = [r for r in rows if "tree_size" in r]
    if not candidates:
        return None
    first = candidates[0]
    if ((first["key"], first["version"]) in bad or
            any(r["status"] not in {"ok", "listed"} or r.get("version", first["version"]) != first["version"]
                for r in rows)):
        return None
    return first


def changed_digests(history, receipts, bad, last):
    changed = []
    for (i, key, old, path), h1 in sorted(receipts.items()):
        if i != 0 or (key, old) in bad:
            continue
        start, end = history[key][0], history[key][-1]
        if any(len(s.get("versions", [])) != 1 or set(s["status"]) - {"listed", "ok"} for s in (start, end)):
            continue
        new = end["versions"][0]
        h2 = receipts.get((last, key, new, path))
        if h2 and h1 != h2 and (key, new) not in bad:
            changed.append({"key": key, "path": path, "versions": [old, new], "sha256": [h1, h2]})
    return changed


def changes(key, scans, bad, receipts, trees, simultaneous):
    old, new = (observed_tree(scan[key], bad) for scan in (scans[0], scans[-1]))
    if not old or not new:
        return {"state": "incomparable"}
    a, b = old["version"], new["version"]
    if a == b:
        return {"state": "same_version", "version": a}
    left, right = trees[key, a], trees[key, b]
    removed, added = left - right, right - left
    candidates = []
    target = defaultdict(list)
    last = len(scans) - 1
    for path in sorted(added):
        digest = receipts.get((last, key, b, path))
        if digest:
            target[digest].append(path)
    for path in sorted(removed):
        digest = receipts.get((0, key, a, path))
        if digest in target and not simultaneous:
            candidates.append({"old": path, "possible": target[digest], "sha256": digest})
    return {"state": "distinct_versions", "versions": [a, b], "only_before": sorted(removed),
            "only_after": sorted(added), "move_candidates": candidates}


def compare(names, verify_local=False):
    issues = []
    snapshots = read_inputs(names, verify_local, issues)
    scans = [group_snapshot(s, issues) for s in snapshots]
    covered = [s["complete"] and all(r["key"] for r in s["rows"]) for s in snapshots]
    bad, receipts, trees, evidence = inventory(scans, issues)
    history = {}
    for key in sorted(set().union(*scans)):
        history[key] = []
        for s, scan, complete in zip(snapshots, scans, covered):
            rows = scan.get(key, [])
            history[key].append({"observed_at": s["observed_at"], **summary(rows, complete, issues)})
            tree = observed_tree(rows, bad)
            for row in rows:
                if "registered_path" in row:
                    row["registered_check"] = "unknown" if not tree else (
                        "present" if row["registered_path"] in trees[key, tree["version"]] else "absent")
    comparison = None
    if len(scans) > 1:
        left, right = scans[0].keys(), scans[-1].keys()
        both = sorted(left & right)
        simultaneous = (datetime.fromisoformat(snapshots[0]["observed_at"]) ==
                        datetime.fromisoformat(snapshots[-1]["observed_at"]))
        comparison = {"both": both, "only_before": sorted(left - right), "only_after": sorted(right - left),
                      "simultaneous": simultaneous,
                      "changed_digest": changed_digests(history, receipts, bad, len(scans) - 1),
                      "trees": {key: changes(key, scans, bad, receipts, trees, simultaneous) for key in both}}
    return {"comparison": comparison, "issues": issues, "history": history, **evidence, "snapshots": snapshots}


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("snapshots", nargs="+", help="按观察时间给出一个或多个相对 JSON 路径")
    parser.add_argument("--verify-local", action="store_true", help="授权核算清单目录内 local 指向的副本")
    args = parser.parse_args()
    try:
        result = compare(args.snapshots, args.verify_local)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return int(bool(result["issues"]))


if __name__ == "__main__":
    sys.exit(main())
