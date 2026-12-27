"""在独立目录实跑单文件入口与已有快照入口，仅使用自编的本地材料。"""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest


HERE = Path(__file__).resolve().parent
DRAFT = HERE.parents[1]
TOOL = "tools/logs-memory/check_file.py"
LIB = "tools/source_diff.py"
NOTE = "资料/note.txt"
CHANGED = "资料/changed.txt"
GOOD = "60c530ea7ffc2dc1a0ab8964a70b9de95584b445f4040a976592c8b8cb01260b"
OTHER = "bdfb75794b59a87807b05722bcdbd7dfdb2dfebc18b0d83af4963c37a5302133"
FILES = {TOOL: DRAFT / TOOL, LIB: DRAFT / LIB, NOTE: HERE / "fixtures/note.txt",
         CHANGED: HERE / "fixtures/changed.txt"}


def source_hashes():
    return {name: hashlib.sha256(p.read_bytes()).hexdigest() for name, p in FILES.items()}


class FileCheckTest(unittest.TestCase):
    def setUp(self):
        self.originals = source_hashes()
        self.assertEqual((self.originals[NOTE], self.originals[CHANGED]), (GOOD, OTHER))
        temp = tempfile.TemporaryDirectory(dir=HERE)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "独立 副本"
        for name, source in FILES.items():
            dest = self.root / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, dest)

    def tearDown(self):
        self.assertEqual(source_hashes(), self.originals)
        for name in (NOTE, CHANGED):
            self.assertEqual(hashlib.sha256((self.root / name).read_bytes()).hexdigest(), self.originals[name])

    def invoke(self, *args, code, script=TOOL):
        p = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", script, *args], cwd=self.root,
                           encoding="utf-8", capture_output=True, timeout=15)
        self.assertEqual(p.returncode, code, p.stderr + p.stdout[:200])
        if code == 2:
            self.assertEqual(p.stdout, "")
            self.assertTrue(p.stderr)
            self.assertNotIn("Traceback", p.stderr)
            return p.stderr
        self.assertFalse(p.stderr)
        return json.loads(p.stdout)

    def test_plain_local_input_vs_snapshot(self):
        data = {"rows": [{"table": "归档", "id": "6", "local": NOTE,
                          "version": "v1", "path": "note.txt", "sha256": GOOD}]}
        batch = self.root / "snapshot.json"
        batch.write_text(json.dumps(data), encoding="utf-8")
        self.assertIn("observed_at", self.invoke(batch.name, "--verify-local", code=2, script=LIB))
        data["observed_at"] = "2030-02-04T09:03:00+08:00"
        batch.write_text(json.dumps(data), encoding="utf-8")
        out = self.invoke(batch.name, "--verify-local", code=1, script=LIB)
        self.assertEqual(out["issues"], [["1.1", "missing_key"]])
        self.assertEqual(out["snapshots"][0]["rows"][0]["local_check"], "verified")

    def test_match_and_uppercase(self):
        for digest in (GOOD, GOOD.upper(), GOOD[:32].upper() + GOOD[32:]):
            with self.subTest(digest=digest):
                out = self.invoke(NOTE, "--sha256", digest, code=0)
                self.assertEqual(out, {"file": NOTE, "status": "match",
                                       "expected_sha256": GOOD, "actual_sha256": GOOD})

    def test_one_byte_change(self):
        out = self.invoke(CHANGED, "--sha256", GOOD, code=1)
        self.assertEqual(out, {"file": CHANGED, "status": "mismatch", "expected_sha256": GOOD, "actual_sha256": OTHER})

    def test_no_baseline(self):
        self.assertEqual(self.invoke(NOTE, code=1),
                         {"file": NOTE, "status": "no_baseline", "expected_sha256": None, "actual_sha256": GOOD})

    def test_missing_with_or_without_baseline(self):
        for args, expected in [((), None), (("--sha256", GOOD), GOOD)]:
            out = self.invoke("资料/absent.txt", *args, code=1)
            self.assertEqual(out, {"file": "资料/absent.txt", "status": "missing",
                                   "expected_sha256": expected, "actual_sha256": None})

    def test_unusable_hash(self):
        for digest in ("", GOOD[:12], GOOD[:63], GOOD + "0", "!" * 64, "０" * 64, GOOD + " ", GOOD + "\n"):
            with self.subTest(digest=digest):
                self.assertIn("--sha256", self.invoke(NOTE, "--sha256", digest, code=2))
        self.invoke(NOTE, "--sha256", GOOD, "--sha256", OTHER, code=2)

    def test_missing_or_changed_library(self):
        lib = self.root / LIB
        # 仅对一次性副本移走依赖，不改原件。
        alternate = lib.with_name("saved.py")
        lib.rename(alternate)
        self.assertIn("依赖", self.invoke(NOTE, "--sha256", GOOD, code=2))
        lib.write_bytes(alternate.read_bytes() + b"\n")
        self.assertIn("依赖", self.invoke(NOTE, "--sha256", GOOD, code=2))

    def test_only_named_file(self):
        another = self.root / "另一个目录"
        another.mkdir()
        shutil.copyfile(self.root / NOTE, another / "note.txt")
        self.assertEqual(self.invoke("note.txt", "--sha256", GOOD, code=1)["status"], "missing")
        self.assertEqual(self.invoke("另一个目录/note.txt", "--sha256", GOOD, code=0)["actual_sha256"], GOOD)

    def test_unsafe_inputs(self):
        outside = self.root.parent / "external.txt"
        outside.write_bytes((self.root / NOTE).read_bytes())
        for name in ("../external.txt", str(outside.resolve()), "资料/../../external.txt", r"..\external.txt",
                     "D:external.txt", "//invalid.example/share", "资料/note.txt:part", "资料", "NUL", "资料//note.txt"):
            with self.subTest(name=name):
                self.assertIn("相对路径", self.invoke(name, "--sha256", GOOD, code=2))

    def test_hard_link(self):
        outside = self.root.parent / "outside.txt"
        outside.write_bytes((self.root / NOTE).read_bytes())
        try:
            os.link(outside, self.root / "alias")
        except OSError:
            self.skipTest("当前目录不可创建硬链接")
        self.assertIn("相对路径", self.invoke("alias", "--sha256", GOOD, code=2))

    def test_directory_link(self):
        outside = self.root.parent / "other"
        outside.mkdir()
        shutil.copyfile(self.root / NOTE, outside / "note.txt")
        link = self.root / "alias"
        if os.name == "nt":
            import _winapi
            if not hasattr(_winapi, "CreateJunction"):
                self.skipTest("没有创建目录联接的测试接口")
            for i in range(4):
                link = self.root / f"alias{i}"
                try:
                    _winapi.CreateJunction(str(outside), str(link))
                    break
                except PermissionError as error:
                    if error.winerror != 32 or i == 3:
                        raise
                    time.sleep(0.1 * 2**i)
            self.addCleanup(link.rmdir)
        else:
            link.symlink_to(outside, target_is_directory=True)
        self.assertEqual(link.resolve(strict=True), outside.resolve(strict=True))
        self.assertIn("相对路径", self.invoke(f"{link.name}/note.txt", "--sha256", GOOD, code=2))

    @unittest.skipUnless(os.name == "nt", "此项用 Windows 独占句柄制造真实读取失败")
    def test_windows_locked_file(self):
        import ctypes
        from ctypes import wintypes as w
        win = ctypes.WinDLL("kernel32", use_last_error=True)
        win.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
        win.CreateFileW.restype = w.HANDLE
        win.CloseHandle.argtypes = [w.HANDLE]
        win.CloseHandle.restype = w.BOOL
        # 仅读、拒绝共享、打开已有的合成副本。测试结束后立即释放。
        handle = win.CreateFileW(str(self.root / NOTE), 0x80000000, 0, None, 3, 0, None)
        if handle == w.HANDLE(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            out = self.invoke(NOTE, "--sha256", GOOD, code=1)
            self.assertEqual(out["status"], "unreadable")
            self.assertIsNone(out["actual_sha256"])
        finally:
            self.assertTrue(win.CloseHandle(handle))
        self.assertEqual(self.invoke(NOTE, "--sha256", GOOD, code=0)["status"], "match")


if __name__ == "__main__":
    unittest.main(verbosity=2)
