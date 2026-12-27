"""对实际命令行做正常与异常检查，逐项输出 JSON 记录。仅用合成文件，不写入输入。"""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parents[1] / "tools/phase3/compare_scores.py"
FILES = (SCRIPT, HERE / "normal.json", HERE / "blocked.json")
BASE = json.loads(FILES[1].read_bytes())
EMPTY = dict(raw_delta=None, rounded_delta=None, raw_tie=None, ranks=None)


def cases():
    yield "normal", BASE, 0, dict(status="ok", raw_delta="0.0102", rounded_delta="0.01",
        display_delta="0.02", raw_tie=False, denominator=4, rows=6,
        excluded={"E": ["missing"], "F": ["ineligible"]},
        ranks={"A": {"rank": 2, "tie_count": 2}, "B": {"rank": 1, "tie_count": 1}})
    yield "blocked", json.loads(FILES[2].read_bytes()), 1, dict(status="unavailable", denominator=0,
        display_delta=None, excluded={"A": ["wrong_version"], "B": ["wrong_panel"]}, **EMPTY)
    yield "pair_subset", dict(BASE, versions={"A": "v2", "B": "v1"}, rows=BASE["rows"][:2]), 0, dict(
        denominator=2, rows=2, excluded={}, ranks={"A": {"rank": 2, "tie_count": 1}, "B": {"rank": 1, "tie_count": 1}})
    yield "reverse", dict(BASE, pair=["B", "A"]), 0, dict(raw_delta="-0.0102",
        rounded_delta="-0.01", display_delta="-0.02")
    yield "higher", dict(BASE, direction="higher"), 0, dict(raw_delta="0.0102",
        ranks={"A": {"rank": 2, "tie_count": 2}, "B": {"rank": 4, "tie_count": 1}})
    yield "equal_raw", dict(BASE, pair=["A", "C"]), 0, dict(raw_delta="0.0000",
        rounded_delta="0.00", display_delta="0.00", raw_tie=True,
        ranks={k: {"rank": 2, "tie_count": 2} for k in "AC"})
    yield "equal_display_not_raw", dict(BASE, pair=["A", "D"]), 0, dict(raw_delta="-0.0049",
        rounded_delta="0.00", display_delta="0.00", raw_tie=False,
        ranks={"A": {"rank": 2, "tie_count": 2}, "D": {"rank": 4, "tie_count": 1}})
    shown = deepcopy(BASE)
    for row in shown["rows"]:
        del row["raw"]
    for other, delta in (("B", "0.02"), ("D", "0.00")):
        yield "display_only_" + other, dict(shown, pair=["A", other]), 1, dict(
            status="display_only", display_delta=delta, denominator=0, **EMPTY)
    no_display = deepcopy(BASE)
    for row in no_display["rows"]:
        row.pop("display")
    yield "raw_only", no_display, 0, dict(display_delta=None, raw_delta="0.0102", rounded_delta="0.01")
    mixed = deepcopy(no_display)
    mixed["rows"][0] = shown["rows"][0]
    yield "mixed_basis", mixed, 1, dict(status="unavailable", denominator=3, display_delta=None, **EMPTY)
    for rule, expected in (("half_up", "-0.01"), ("half_even", "0.00")):
        sample = deepcopy(no_display)
        sample["rounding"] = rule
        sample["rows"][0]["raw"] = "-0.005"
        sample["rows"][1]["raw"] = "0"
        yield rule, sample, 0, dict(raw_delta="-0.005", rounded_delta=expected, denominator=4)
    precise = deepcopy(no_display)
    precise["rows"][0]["raw"] = "999999999999999999999999999999.000000000000000001"
    precise["rows"][1]["raw"] = "999999999999999999999999999999.000000000000000000"
    yield "exact_decimal", precise, 0, dict(raw_delta="0.000000000000000001", raw_tie=False)

    for key in BASE["basis"]:
        sample = deepcopy(BASE)
        sample["rows"][0]["basis"][key] = "different"
        yield "wrong_" + key, sample, 1, "wrong_" + key
    for reason, change in (
        ("wrong_version", {"version": "v9"}), ("missing_version", {"version": None}),
        ("hidden", {"state": "hidden"}), ("missing", {"state": "missing"}),
        ("unknown_state", {"state": None}), ("missing_score", {"raw": None, "display": None}),
        ("ineligible", {"eligible": False}), ("unknown_eligibility", {"eligible": None}),
        ("display_mismatch", {"display": "1.11"}),
    ):
        sample = deepcopy(BASE)
        sample["rows"][0].update(change)
        yield reason, sample, 1, reason
    sample = deepcopy(BASE)
    del sample["rows"][0]["basis"]["rule"]
    yield "missing_rule", sample, 1, "missing_rule"
    yield "missing_row", dict(BASE, rows=BASE["rows"][1:]), 1, "missing_row"
    other = deepcopy(BASE)
    other["rows"][3]["basis"]["panel"] = "P2"
    other["rows"].append(dict(BASE["rows"][0], id="X"))
    yield "other_peer", other, 0, dict(denominator=3, excluded={"D": ["wrong_panel"],
        "E": ["missing"], "F": ["ineligible"], "X": ["unplanned"]})

    yield "duplicate_id", dict(BASE, rows=BASE["rows"]+[BASE["rows"][2]]), 2, "重复"
    yield "duplicate_key", b'{"rows": [],"rows":[]}', 2, "重复"
    yield "duplicate_pair", dict(BASE, pair=["A", "A"]), 2, "pair"
    yield "unknown_direction", dict(BASE, direction=""), 2, "direction"
    yield "unknown_rounding", dict(BASE, rounding="other"), 2, "rounding"
    yield "invalid_places", dict(BASE, places=True), 2, "places"
    yield "missing_plan", dict(BASE, versions={}), 2, "pair"
    yield "unknown_field", dict(BASE, adopted=True), 2, "字段"
    yield "not_json", b"{", 2, "输入无效"
    yield "non_finite_json", b'{"rows":NaN}', 2, "非有限"
    for i, value in enumerate(["NaN", "Infinity", "1e2", " 2", True, 0, "1."+"1"*19, "2"*31]):
        sample = deepcopy(BASE)
        sample["rows"][0]["raw"] = value
        yield f"bad_number_{i}", sample, 2, "十进制"
    for key, value, reason in (("version", 1, "版本"), ("eligible", "yes", "eligible"), ("state", "listed", "state"),
                               ("display", "1.120", "展示位数"), ("id", " ", "标识")):
        sample = deepcopy(BASE)
        sample["rows"][0][key] = value
        yield "bad_" + key, sample, 2, reason


def verify(p, code, expected):
    if p.returncode != code:
        return False
    if code == 2:
        return not p.stdout and expected in p.stderr and "Traceback" not in p.stderr
    if p.stderr:
        return False
    result = json.loads(p.stdout)
    if isinstance(expected, str):
        if result["excluded"].get("A") != [expected]:
            return False
        expected = dict(status="unavailable", display_delta=None, denominator=3, **EMPTY)
    return all(k in result and result[k] == v for k, v in expected.items())


def hashes():
    return {p.name: sha256(p.read_bytes()).hexdigest() for p in FILES}


def main():
    before = hashes()
    checks = {}
    with TemporaryDirectory(prefix="独立 复跑-", dir=HERE) as d:
        root = Path(d)
        tool = root / SCRIPT.name
        tool.write_bytes(SCRIPT.read_bytes())
        for name, sample, code, expected in cases():
            raw = sample if isinstance(sample, bytes) else json.dumps(sample).encode()
            p = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", tool.name],
                               input=raw, cwd=root, capture_output=True, timeout=15)
            p.stdout, p.stderr = p.stdout.decode(), p.stderr.decode()
            passed = verify(p, code, expected)
            if name in checks:
                raise ValueError("重复用例名")
            checks[name] = {"pass": passed, "exit": p.returncode,
                            "output": json.loads(p.stdout) if p.stdout else p.stderr.strip()}
        if sorted(root.iterdir()) != [tool] or tool.read_bytes() != SCRIPT.read_bytes():
            raise ValueError("工具或临时目录发生变化")
    if hashes() != before:
        raise ValueError("原件变化")
    failed = [k for k, v in checks.items() if not v["pass"]]
    print(json.dumps({"sha256": before, "total": len(checks), "failed": failed, "skipped": [],
                      "unchanged": True, "cases": checks}, ensure_ascii=False, indent=2))
    return int(bool(failed))


if __name__ == "__main__":
    sys.exit(main())
