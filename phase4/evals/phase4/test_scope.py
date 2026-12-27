"""从任意目录运行，仅在脚本同级新建临时合成副本。输出逐项预期与实测 JSON。"""

from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


HERE = Path(__file__).resolve().parent
TOOLS = HERE.parents[1] / "tools"
SCRIPT = "phase4/check_scope.py"
LIB = "source_diff.py"


def check(value, name):
    if not value:
        raise AssertionError(name)


def digest(raw):
    return sha256(raw).hexdigest()


def encoded(data):
    return json.dumps(data, ensure_ascii=False).encode()


def write(root, name, data):
    p = root / name
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("xb") as stream:
        stream.write(data if isinstance(data, bytes) else encoded(data))


def snapshot(p):
    return {f.relative_to(p).as_posix(): digest(f.read_bytes()) for f in sorted(p.rglob("*")) if f.is_file()}


def select(obj, key):
    for name in key.split("."):
        obj = obj[int(name)] if isinstance(obj, list) else obj[name]
    return obj


def run(root, tools):
    results, skipped = [], []
    for k, v in tools.items():
        write(root / "工具", k, v)
    for folder in ("缺依赖", "异版"):
        write(root / folder, SCRIPT, tools[SCRIPT])
    write(root / "异版", LIB, b"raise AssertionError()\n")
    write(root, "边界.txt", b"abc")
    work = root / "授权 副本"
    work.mkdir()

    def case(key, label, args, code, want, package="工具"):
        before = snapshot(root)
        proc = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(root / package / SCRIPT), *args],
                              cwd=work, capture_output=True, encoding="utf-8", timeout=30)
        check(snapshot(root) == before, key + " 改写副本")
        check(proc.returncode == code and "Traceback" not in proc.stderr, key + " 退出码或异常")
        if code == 2:
            check(not proc.stdout and want in proc.stderr, key + " 未拒绝或泄漏部分比较")
            actual = {"stdout": "", "stderr": proc.stderr.strip().splitlines()[-1]}
        else:
            check(not proc.stderr, key + " 标准错误")
            out = json.loads(proc.stdout)
            actual = {k: select(out, k) for k in want}
            check(encoded(actual) == encoded(want), key + " 实测偏差 " + str(actual))
        results.append(dict(case=key, input=label, package=package, args=args,
                            expected_exit=code, exit=proc.returncode, expected=want, actual=actual))

    def files(key, label, rows, code, want, package="工具"):
        path = key + ".json"
        write(work, path, {"files": rows})
        case(key, label, ["files", path], code, want, package)

    a, b = b"alpha\n", b"bravo\n"
    old = dict(path="甲/同名.txt", bytes=len(a), sha256=digest(a).upper())
    new = dict(path="乙/同名.txt", bytes=len(b), sha256=digest(b))
    write(work, old["path"], a)
    write(work, new["path"], b)
    write(work, "空.txt", b"")
    files("F01", "同名不同目录、大小写摘要和零字节件",
          [old, new, dict(path="空.txt", bytes=0, sha256=digest(b""))], 0,
          {"listed": 3, "read": 3, "compared": 3, "matched": 3, "items.0.actual_sha256": digest(a)})
    files("F02", "等长错版及长度声明错误",
          [dict(old, sha256=digest(b)), dict(new, bytes=1)], 1,
          {"compared": 2, "matched": 0, "items.0.status": "mismatch", "items.0.bytes_match": True,
           "items.0.sha256_match": False, "items.1.status": "mismatch", "items.1.sha256_match": True})
    files("F03", "有件、缺件及无对照混合",
          [old, dict(new, path="丙/同名.txt"), dict(path=new["path"])], 1,
          {"listed": 3, "read": 2, "compared": 1, "matched": 1, "items.1.status": "missing",
           "items.2.status": "no_baseline", "items.2.actual_sha256": digest(b)})
    files("F04", "只有一项基线，即使单项相符也不算完整核验",
          [dict(old, bytes=None), dict(new, sha256=None)], 1,
          {"read": 2, "compared": 0, "matched": 0, "items.0.sha256_match": True,
           "items.1.bytes_match": True, "items.0.status": "no_baseline", "items.1.status": "no_baseline"})
    files("F05", "仅有字节数且明确不符", [dict(path=old["path"], bytes=1)], 1,
          {"items.0.status": "mismatch", "items.0.sha256_match": None, "compared": 0})
    files("F06", "空清单", [], 1, {"listed": 0, "read": 0, "compared": 0, "matched": 0})
    files("F07", "全缺", [dict(old, path="无件")], 1, {"read": 0, "compared": 0, "items.0.status": "missing"})
    files("F08", "重复路径的大小写变体", [old, dict(old, path="甲/同名.TXT")], 2, "路径重复")
    files("F09", "布尔值冒充字节数", [dict(old, bytes=True)], 2, "非负整数")
    files("F10", "短摘要", [dict(old, sha256="1234")], 2, "完整 SHA-256")
    files("F11", "后项越界", [old, dict(path="../边界.txt")], 2, "路径非法")
    files("F12", "设备名", [dict(path="NUL.txt")], 2, "路径非法")
    files("F13", "目录冒充单件", [dict(path="甲")], 2, "普通文件")
    files("F14", "拒绝未约定的恢复声明", [dict(old, restored=True)], 2, "仅支持")
    write(work, "重键.json", b'{"files":[],"files":[]}')
    case("F15", "重名字段", ["files", "重键.json"], 2, "重名字段")
    case("F16", "清单越界", ["files", "../边界.txt"], 2, "相对文件路径")
    try:
        os.link(root / "边界.txt", work / "链接.txt")
    except OSError:
        skipped.append("F17 当前文件系统不能创建硬链接")
    else:
        files("F17", "指向另一合成目录的硬链接", [dict(path="链接.txt")], 2, "普通文件")

    path = "data/D1.md"
    row = dict(path=path, id="D1")
    fields = dict(id="D1", round="R1", date="2030-01-01", title="登记", owner="shared",
                  version="v1", source="附件/甲.txt")
    body = "甲 & 乙\n  保留中间空白"
    record = dict(**fields, section="data", path=path, body=body)
    md = "---\n" + "".join(f"{k}: {v}\n" for k, v in fields.items()) + "---\n\n" + body + "\n"
    write(work, path, md.replace("\n", "\r\n").encode("utf-8-sig"))

    def board(key, label, rows, code, want, expected=None, issues=(), raw=None):
        doc = {"records": rows}
        if issues is not None:
            doc["issues"] = issues
        page = b"<p>D1</p><script>record='D1'</script>\n<script id='files' type='application/json'>\n"
        page += encoded(doc) + b"\n</script>"
        write(work, key + ".html", raw if raw is not None else page)
        write(work, key + ".json", {"records": [row] if expected is None else expected})
        case(key, label, ["board", key + ".json", key + ".html"], code, want)

    board("P01", "换行、BOM、属性顺序及正文内部空白", [record], 0,
          {"listed": 1, "received": 1, "matched": 1, "items.0.diff_fields": [], "actual.0.invalid": False})
    board("P02", "仅正文或其他脚本提到编号，无构建诊断", [], 1,
          {"received": 0, "items.0.presence": "unlisted", "items.0.diagnostic": None,
           "issue_count": None}, issues=None)
    board("P03", "同号错目录", [dict(record, path="code/D1.md", section="code")], 1,
          {"compared": 0, "items.0.presence": "unlisted", "actual.0.unexpected": True})
    board("P04", "同路径错号", [dict(record, id="d1")], 1,
          {"matched": 0, "items.0.presence": "unlisted", "actual.0.unexpected": True})
    board("P05", "同号同路径但表头、状态、引用及正文变化",
          [dict(record, state="待核", version="v2", source="乙", refs="X1", body="乙")], 1,
          {"compared": 1, "matched": 0, "items.0.diff_fields": ["body", "refs", "source", "state", "version"],
           "actual.0.state": "待核", "actual.0.broken_refs": ["X1"]})
    board("P06", "收录且原文一致，页面标记失效", [dict(record, invalid=True)], 1,
          {"matched": 1, "items.0.presence": "present", "actual.0.invalid": True})
    board("P07", "同号同路径收录两份", [record, record], 1,
          {"received": 2, "duplicate_ids.actual": ["d1"], "duplicate_paths": ["data/d1.md"],
           "items.0.presence": "ambiguous", "compared": 0})
    board("P08", "页面多收，不能只查声明条目", [record, dict(record, path="data/D2.md", id="D2")], 1,
          {"listed": 1, "received": 2, "matched": 1, "actual.1.unexpected": True})
    board("P09", "两边都空", [], 1, {"received": 0, "compared": 0}, expected=[])
    board("P10", "页面尚在，原件缺失", [dict(record, path="data/旧/D1.md")], 1,
          {"items.0.source_status": "missing", "items.0.presence": "present", "compared": 0},
          expected=[dict(row, path="data/旧/D1.md")])
    board("P11", "原件编号不同", [dict(record, id="X1")], 1,
          {"items.0.source_status": "id_mismatch", "items.0.diff_fields": ["id"]}, expected=[dict(row, id="X1")])
    board("P12", "其他路径的诊断不能套用", [], 1,
          {"items.0.presence": "unlisted", "items.0.diagnostic": None}, issues=["data/旧/D1.md · 缺 title"])
    board("P13", "清单内记录路径越界", [], 2, "路径非法", expected=[dict(row, path="../D1.md")])
    board("P14", "仅全文命中", [], 2, "script#files", raw=b"<p>id=files D1 records</p>")
    tag = b'<script type="application/json" id="files">'
    board("P15", "数据节点重复", [], 2, "记录脚本重复", raw=(tag + b'{"records":[]}</script>') * 2)
    board("P16", "缺记录集合", [], 2, "records", raw=tag + b"{}</script>")
    board("P17", "损坏数据节点", [], 2, "script#files", raw=tag + b'{"records":[]}')
    write(work, "data/损坏.md", b"\xff")
    board("P18", "原件不可解码", [], 1, {"items.0.source_status": "unreadable"},
          expected=[dict(row, path="data/损坏.md")])
    case("P19", "明确指定的页面缺件", ["board", "P01.json", "无页.html"], 2, "页面不存在")
    case("P20", "拒读根外页面", ["board", "P01.json", "../边界.txt"], 2, "相对文件路径")
    board("P21", "记录相符但没有诊断字段", [record], 1, {"matched": 1, "issue_count": None}, issues=None)
    board("P22", "页面引用含无效 Unicode", [], 2, "解析失败",
          raw=tag + encoded({"records":[dict(record, refs="REPLACE")]}).replace(b"REPLACE", b"\\ud800") + b"</script>")
    files("D01", "无依赖", [old], 2, "依赖", "缺依赖")
    files("D02", "依赖版本错误", [old], 2, "依赖", "异版")
    return dict(passed=len(results), skipped=skipped, cases=results)


def main():
    tools = {k: (TOOLS / k).read_bytes() for k in (SCRIPT, LIB)}
    with TemporaryDirectory(prefix="合成 核对 ", dir=HERE) as d:
        result = run(Path(d), tools)
    check(all((TOOLS / k).read_bytes() == v for k, v in tools.items()), "工具原件变化")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
