"""合成的跨来源回执测试。从样包根运行 python -I -B -X utf8 evals/test_cross_source.py。"""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


HERE = Path(__file__).resolve().parent
URL = "https://papers.example.invalid/record"
COPY = "https://shelf.example.invalid/copy"
FILES = {"paper.txt": b"Section two\n", "copy.txt": b"Section two\n", "export.txt": b"Section two\r\n"}


def record(**values):
    return {"table": "论文表", "id": "07", "url": URL, **values}


def receipt(name="paper.txt", **values):
    return {**record(status="ok", version="edition-1", path="text.txt", local=name,
                     sha256=hashlib.sha256(FILES[name]).hexdigest()), **values}


class CrossSourceTest(unittest.TestCase):
    def compare(self, *scans, code=0):
        with tempfile.TemporaryDirectory(dir=HERE) as temp:
            root = Path(temp)
            for name, body in FILES.items():
                (root / name).write_bytes(body)
            names = []
            for n, rows in enumerate(scans, 1):
                data = {"observed_at": f"2026-02-0{n}T12:00:00Z", "rows": rows}
                name = f"day{n}.json"
                (root / name).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
                names.append(name)
            args = [sys.executable, "-I", "-B", "-X", "utf8", str(HERE.parent / "tools/source_diff.py"),
                    *names, "--verify-local"]
            run = subprocess.run(args, cwd=root, encoding="utf-8", capture_output=True, timeout=15)
        self.assertEqual(run.returncode, code, run.stderr + run.stdout[:300])
        if code == 2:
            self.assertEqual(run.stdout, "")
            self.assertNotIn("Traceback", run.stderr)
            return run.stderr
        self.assertFalse(run.stderr)
        return json.loads(run.stdout)

    def test_missing_body_is_distinct_from_failed_access(self):
        # 操作者已确认响应仅有检查页。程序只接收这个观察结果。
        shell = record(status="missing", missing_item="目标正文（200 仅检查页）")
        result = self.compare([receipt()], [shell], [record(status="unreachable")], [receipt()])
        self.assertEqual([e["status"] for e in result["history"][URL]],
                         [["ok"], ["missing"], ["unreachable"], ["ok"]])
        self.assertEqual(result["snapshots"][1]["rows"][0]["missing_item"], shell["missing_item"])
        self.assertEqual(result["same_receipt"], [{"rows": ["1.1", "4.1"], "all_verified": True}])
        self.assertEqual(result["comparison"]["changed_digest"], [])

    def test_missing_requires_detail(self):
        self.assertEqual(self.compare([record(status="missing")], code=1)["issues"],
                         [["1.1", "missing_detail"]])
        self.assertIn("missing_item", self.compare([record(status="ok", missing_item="正文")], code=2))
        self.assertIn("missing_item", self.compare([record(status="missing", missing_item="")], code=2))

    def test_byte_identical_mirror_and_unavailable_original(self):
        copy = receipt("copy.txt", table="馆藏表", url=COPY)
        result = self.compare([receipt(), copy], [record(status="missing", missing_item="正文"), copy])
        self.assertEqual(set(result["comparison"]["both"]), {URL, COPY})
        self.assertEqual(result["same_receipt"], [{"rows": ["1.2", "2.2"], "all_verified": True}])
        self.assertEqual(set(result["same_hash_other_keys"][0]["keys"]), {URL, COPY})

    def test_reformatted_copy(self):
        result = self.compare([receipt(), receipt("export.txt", table="导出表", url=COPY)])
        self.assertEqual(len(result["history"]), 2)
        self.assertFalse(result["same_hash_other_keys"])
        self.assertFalse(result["same_receipt"])

    def test_unknown_version_does_not_match(self):
        other = receipt()
        other.pop("version")
        result = self.compare([receipt()], [other], code=1)
        self.assertEqual(result["issues"], [["2.1", "missing_version"]])
        self.assertFalse(result["same_receipt"])
        self.assertEqual(result["snapshots"][1]["rows"][0]["local_check"], "verified")

    def test_fixed_version_conflict(self):
        result = self.compare([receipt()], [receipt("export.txt")], code=1)
        self.assertEqual(result["issues"], [[["1.1", "2.1"], "digest_conflict"]])
        self.assertFalse(result["same_receipt"])
        self.assertFalse(result["comparison"]["changed_digest"])

    def test_different_version_is_a_byte_difference_only(self):
        result = self.compare([receipt()], [receipt("export.txt", version="edition-2")])
        self.assertEqual(result["comparison"]["changed_digest"][0]["versions"], ["edition-1", "edition-2"])
        self.assertFalse(result["same_receipt"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
