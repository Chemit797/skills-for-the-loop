"""从独立样包运行。所有临时副本只在本目录创建，不访问网络。"""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest


HERE = Path(__file__).resolve().parent
TOOL = HERE.parent / "tools/source_diff.py"
SAMPLE = HERE / "source_diff"
KEY = "demo/example"
A, B, C = ("2026-01-0" + str(i) + "T08:00:00Z" for i in range(1, 4))
H = hashlib.sha256(b"demo file").hexdigest()
J = hashlib.sha256(b"demo revised").hexdigest()


def item(**fields):
    return {"table": "表", "id": "01", "repo": KEY, **fields}


def file_row(**fields):
    return item(**{"path": "doc/README.md", "version": "fix-1", "sha256": H, "status": "ok", **fields})


def snap(*rows, when=A, **fields):
    return {"observed_at": when, "rows": rows, **fields}


class SourceDiffTest(unittest.TestCase):
    def setUp(self):
        space = tempfile.TemporaryDirectory(dir=HERE)
        self.addCleanup(space.cleanup)
        self.root = Path(space.name)
        self.box = self.root / "data"
        self.box.mkdir()
        (self.box / "file.txt").write_bytes(b"demo file")
        (self.root / "outside.txt").write_bytes(b"unlisted")

    def run_tool(self, *names, cwd=None, code=0, verify=False):
        args = [sys.executable, "-I", "-B", "-X", "utf8", str(TOOL), *names]
        if verify:
            args.append("--verify-local")
        result = subprocess.run(args, cwd=cwd or self.root, capture_output=True, encoding="utf-8", timeout=15)
        self.assertEqual(result.returncode, code, result.stderr + result.stdout[:400])
        if code == 2:
            self.assertNotIn("Traceback", result.stderr)
            self.assertTrue(result.stderr)
            self.assertFalse(result.stdout)
            return result.stderr
        self.assertFalse(result.stderr)
        return json.loads(result.stdout)

    def check(self, *data, **options):
        paths = []
        for i, value in enumerate(data):
            name = f"data/{i}.json"
            raw = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
            (self.root / name).write_text(raw, encoding="utf-8-sig")
            paths.append(name)
        return self.run_tool(*paths, **options)

    def test_sample(self):
        out = self.run_tool("before.json", "after.json", cwd=SAMPLE, verify=True)
        diff = out["comparison"]
        self.assertEqual(diff["both"], [KEY, "demo/stable"])
        self.assertEqual(diff["only_before"], ["https://example.invalid/series/intro"])
        self.assertEqual(diff["only_after"], ["demo/mirror"])
        self.assertEqual(out["same_receipt"], [{"rows": ["1.3", "2.3"], "all_verified": True}])
        self.assertEqual(len(out["same_name"]), 2)
        self.assertEqual(out["same_hash_other_keys"][0]["keys"], [KEY, "demo/mirror", "demo/stable"])
        self.assertEqual(diff["changed_digest"][0]["path"], "README.md")
        tree = diff["trees"][KEY]
        self.assertEqual(tree["only_before"], ["doc/README.md"])
        self.assertEqual(tree["only_after"], ["notes/README.md"])
        self.assertEqual(tree["move_candidates"], [{"old": "doc/README.md", "possible": ["notes/README.md"], "sha256": H}])
        self.assertEqual(out["snapshots"][1]["rows"][0]["registered_check"], "absent")
        self.assertEqual(sum(r.get("local_check") == "verified" for s in out["snapshots"] for r in s["rows"]), 7)
        self.assertFalse(out["issues"])

    def test_first_no_previous(self):
        out = self.check(snap(item()))
        self.assertIsNone(out["comparison"])
        self.assertEqual(out["history"][KEY][0]["status"], ["listed"])
        self.assertEqual(out["snapshots"][0]["rows"][0]["id"], "01")

    def test_timeline_and_repeated_exports(self):
        out = self.run_tool("before.json", "before.json", "during.json", "after.json", cwd=SAMPLE)
        self.assertEqual(out["snapshots"][0]["inputs"], [1, 2])
        self.assertEqual([r["status"] for r in out["history"]["demo/stable"]], [["ok"], ["unreachable"], ["ok"]])
        self.assertEqual(out["history"][KEY][1]["status"], ["unobserved"])
        self.assertEqual(out["history"][KEY][1]["observed_at"], B)
        self.assertEqual(out["history"]["demo/mirror"][0]["status"], ["not_listed"])
        self.assertEqual(out["comparison"]["only_after"], ["demo/mirror"])
        self.assertFalse(out["same_receipt"][0]["all_verified"])

    def test_identical_row_keeps_reference(self):
        out = self.check(snap(file_row(), file_row()))
        self.assertEqual(out["snapshots"][0]["rows"][1]["duplicate_of"], "1.1")
        self.assertFalse(out["same_receipt"])

    def test_source_keys_path_case_and_provenance(self):
        blog = {"table": "表", "id": "15", "url": "https://example.invalid/News"}
        out = self.check(snap(item(repo="Demo/Example"), blog),
                         snap(item(table="另表", id="15"), dict(blog, id="9", url=blog["url"].lower()), when=B))
        self.assertEqual(out["comparison"]["both"], [KEY])
        self.assertEqual(out["comparison"]["only_before"], [blog["url"]])
        self.assertEqual(out["snapshots"][1]["rows"][0]["table"], "另表")
        self.assertEqual(out["snapshots"][1]["rows"][0]["id"], "15")
        out = self.check(snap(file_row(), file_row(path="Doc/README.md"), file_row(path="doc/readme.md")))
        self.assertEqual(out["same_name"][0]["paths"], ["Doc/README.md", "doc/README.md"])
        self.assertFalse(out["same_receipt"])

    def test_distinct_tables_same_instant(self):
        out = self.check(snap(file_row(tree=["doc/README.md"])),
                         snap(file_row(table="乙", path="a", version="fix-2", tree=["a"]), when="2026-01-01T16:00:00+08:00"))
        self.assertTrue(out["comparison"]["simultaneous"])
        self.assertFalse(out["comparison"]["trees"][KEY]["move_candidates"])

    def test_invalid_offset_fields(self):
        for offset in ("+08:60", "-08:60", "+00:99", "-00:99", "+24:00", "-24:00"):
            with self.subTest(offset=offset):
                error = self.check(snap(item(), when="2026-01-01T00:00:00" + offset),
                                   snap(item(table="乙"), when="2026-01-01T00:00:00+09:00"), code=2)
                self.assertIn("输入 1", error)
                self.assertIn("observed_at", error)

    def test_invalid_offset_in_second_snapshot(self):
        error = self.check(snap(item(), when="2026-01-01T00:00:00+09:00"),
                           snap(item(table="乙"), when="2026-01-01T00:00:00+08:60"), code=2)
        self.assertIn("输入 2", error)
        self.assertIn("observed_at", error)

    def test_minute_offsets_same_instant_across_dates(self):
        for first, second in (("2026-01-01T00:00:00+05:45", "2025-12-31T14:45:00-03:30"),
                              ("2026-01-01T23:59:00+23:59", "2025-12-31T00:01:00-23:59")):
            with self.subTest(first=first, second=second):
                out = self.check(snap(item(), when=first), snap(item(table="乙"), when=second))
                self.assertTrue(out["comparison"]["simultaneous"])

    def test_minute_offset_reverses_chronology(self):
        error = self.check(snap(item(), when="2025-12-31T18:15:01Z"),
                           snap(item(table="乙"), when="2026-01-01T00:00:00+05:45"), code=2)
        self.assertIn("输入 2 快照次序倒置", error)

    def test_incomplete_or_missing_observations(self):
        out = self.check(snap(item()), snap(item(status="missing", missing_item="正文"), when=B),
                         snap(when=C, complete=False))
        self.assertEqual(out["comparison"]["only_before"], [KEY])
        self.assertEqual([r["status"] for r in out["history"][KEY]], [["listed"], ["missing"], ["unobserved"]])
        self.assertEqual(out["snapshots"][1]["rows"][0]["missing_item"], "正文")
        out = self.check(snap(item(status="missing")), code=1)
        self.assertIn(["1.1", "missing_detail"], out["issues"])

    def test_no_full_tree_no_move(self):
        out = self.check(snap(file_row()), snap(file_row(path="new", version="fix-2", registered_path="old"), when=B))
        self.assertEqual(out["comparison"]["trees"][KEY], {"state": "incomparable"})
        self.assertEqual(out["snapshots"][1]["rows"][0]["registered_check"], "unknown")

    def test_changed_digest_without_tree(self):
        out = self.check(snap(file_row()), snap(file_row(version="fix-2", sha256=J), when=B))
        self.assertEqual(out["comparison"]["changed_digest"][0]["sha256"], [H, J])
        self.assertFalse(out["same_receipt"])

    def test_no_similarity_and_no_same_revision_move(self):
        old = snap(file_row(tree=["doc/README.md"]))
        out = self.check(old, snap(file_row(tree=["docs/README.md"], version="fix-2",
                                           path="docs/README.md", sha256=J), when=B))
        self.assertFalse(out["comparison"]["trees"][KEY]["move_candidates"])
        out = self.check(old, snap(file_row(tree=["doc/README.md"], registered_path="doc/README.md"), when=B))
        self.assertEqual(out["comparison"]["trees"][KEY]["state"], "same_version")
        self.assertEqual(out["snapshots"][1]["rows"][0]["registered_check"], "present")

    def test_conflicting_tree_and_hash(self):
        out = self.check(snap(file_row(tree=["doc/README.md"])),
                         snap(file_row(tree=["doc/README.md", "a"], sha256=J, registered_path="a"), when=B), code=1)
        self.assertEqual({issue[1] for issue in out["issues"]}, {"tree_conflict", "digest_conflict"})
        self.assertFalse(out["same_receipt"])
        self.assertFalse(out["comparison"]["changed_digest"])
        self.assertEqual(out["comparison"]["trees"][KEY]["state"], "incomparable")
        self.assertEqual(out["snapshots"][1]["rows"][0]["registered_check"], "unknown")
        out = self.check(snap(file_row(tree=[])), code=1)
        self.assertEqual(out["issues"][0][1], "receipt_outside_tree")

    def test_provenance_and_status_conflicts(self):
        out = self.check(snap(item(status="ok"), item(status="unreachable"), item(repo="demo/other")), code=1)
        self.assertEqual({issue[1] for issue in out["issues"]}, {"status_conflict", "id_multiple_keys"})
        self.assertEqual(len(out["history"]), 2)
        out = self.check(snap(file_row(version="fix-2"), file_row()), code=1)
        self.assertEqual(out["issues"][0][1], "multiple_versions")

    def test_partial_rows(self):
        out = self.check(snap({"table": "乙"}, item(sha256=H), item(path="a", version="main"),
                              file_row(sha256="short")), code=1)
        self.assertEqual({i[1] for i in out["issues"]}, {"missing_id", "missing_key", "missing_path",
                         "missing_version", "floating_version", "missing_sha256", "invalid_sha256"})
        self.assertFalse(out["same_receipt"])
        self.assertEqual(len(out["snapshots"][0]["rows"]), 4)
        out = self.check(snap(item()), snap({"table": "乙", "id": "15"}, when=B, complete=True), code=1)
        self.assertEqual(out["history"][KEY][1]["status"], ["unobserved"])

    def test_local_requires_opt_in_and_matches_bytes(self):
        rows = snap(file_row(local="missing.txt"), file_row(path="b", local="file.txt", sha256=J),
                    file_row(path="c", local="file.txt", sha256=H.upper()),
                    item(path="d", version="v1", local="file.txt", repo="demo/other", id="9"))
        unchecked = self.check(rows, code=1)
        self.assertTrue(all(r["local_check"] == "unchecked" for r in unchecked["snapshots"][0]["rows"]))
        out = self.check(rows, verify=True, code=1)
        checks = out["snapshots"][0]["rows"]
        self.assertEqual([r["local_check"] for r in checks], ["broken", "mismatch", "verified", "no_digest"])
        self.assertEqual(checks[-1]["local_sha256"], H)
        self.assertFalse(out["same_receipt"])

    def test_invalid_copy_no_match(self):
        out = self.check(snap(file_row(local="file.txt")),
                         snap(file_row(local="absent"), when=B), verify=True, code=1)
        self.assertFalse(out["same_receipt"])
        self.assertEqual(out["issues"][0][1], "local_broken")

    def test_unsafe_local_paths(self):
        paths = ("../outside.txt", "sub/../../outside.txt", "/outside.txt", r"..\outside.txt",
                 r"C:\outside.txt", "D:sample", "//invalid.example/test", "file.txt:stream", "CON.txt", "dir./a")
        rows = snap(*(file_row(local=p) for p in paths))
        out = self.check(rows, verify=True, code=1)
        for row in out["snapshots"][0]["rows"]:
            self.assertEqual(row["local_check"], "unsafe")
            self.assertNotIn("local_sha256", row)
            self.assertNotIn("local", row)

    def test_hardlink(self):
        try:
            os.link(self.root / "outside.txt", self.box / "alias")
        except OSError:
            self.skipTest("当前目录无法创建硬链接")
        out = self.check(snap(file_row(local="alias")), verify=True, code=1)
        self.assertEqual(out["issues"], [["1.1", "local_unsafe"]])

    def test_symlink_parent(self):
        target = self.root / "other"
        target.mkdir()
        (target / "file.txt").write_bytes(b"demo file")
        try:
            (self.box / "alias").symlink_to(target, target_is_directory=True)
        except OSError:
            self.skipTest("当前账户不能创建目录符号链接")
        out = self.check(snap(file_row(local="alias/file.txt")), verify=True, code=1)
        self.assertEqual(out["issues"], [["1.1", "local_unsafe"]])

    @unittest.skipUnless(os.name == "nt", "Windows 目录联接")
    def test_windows_junction(self):
        import _winapi
        if not hasattr(_winapi, "CreateJunction"):
            self.skipTest("当前解释器不支持创建目录联接")
        target = self.root / "other"
        target.mkdir()
        (target / "file.txt").write_bytes(b"demo file")
        # 新目录偶有短暂共享冲突。仅重建测试夹具，不重试被测程序或断言。
        for attempt in range(4):
            alias = self.box / f"alias{attempt}"
            try:
                _winapi.CreateJunction(str(target), str(alias))
                break
            except PermissionError as exc:
                if exc.winerror != 32 or attempt == 3:
                    raise
                time.sleep(0.1 * (2 ** attempt))
        try:
            self.assertEqual(alias.resolve(strict=True), target.resolve(strict=True))
            out = self.check(snap(file_row(local=f"{alias.name}/file.txt")), verify=True, code=1)
            self.assertEqual(out["issues"], [["1.1", "local_unsafe"]])
            self.assertNotIn("local_sha256", out["snapshots"][0]["rows"][0])
        finally:
            alias.rmdir()

    def test_unreadable_and_outside_snapshot(self):
        for path in ("data/no.json", "../outside.json", "data/../outside.txt", "data"):
            with self.subTest(path=path):
                self.run_tool(path, code=2)

    def test_invalid_input(self):
        for value in ("{", '{"rows":[],"rows":[]}', [], {}, snap(ok=True), snap(when="2000-01-01"),
                      snap(when="2026-02-31T12:00:00Z"), snap(complete="false"), snap(item(status="other")),
                      snap(item(repo="only")), snap(item(url="https://example.invalid/")),
                      snap({"url": "https://invalid.example:bad/"}), snap(item(tree=[])),
                      snap(file_row(path="../a")), snap(file_row(tree=["A", "A"])), snap(item(extra=5))):
            with self.subTest(value=value):
                self.check(value, code=2)

    def test_order_and_conflicting_exports(self):
        self.check(snap(item(), when=B), snap(item()), code=2)
        self.check(snap(item()), snap(item(status="ok")), code=2)
        self.check(snap(item()), snap(), code=2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
