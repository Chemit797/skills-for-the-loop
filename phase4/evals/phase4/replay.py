"""只回放随包的青石书库合成样件。对照两张留存页，不启动生成器或执行查询。"""
import csv
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
BASE = HERE.parents[1]
TOOL = "tools/phase4/check_scope.py"
TRACE = "examples/phase4/trace/project/"
BOARD = "examples/phase4/board/"
# 只读这些固定版本。目录中的其他文件不会被拿来补缺。
PINS = {
  "examples/phase4/board/amend/logs/L15.md": "d80da13aa9aa7fc76001b27e3e1bc8fc471e15012fa5725bc9e02ce573f395d9",
  "examples/phase4/board/amend/memory/M15.md": "ad5e34ef5cb9b71b1d744998a49b441aaa4f6dd40425b486b6082b7bfc7536bf",
  "examples/phase4/board/arrival/evaluation/附件/report.csv": "0e85a71354754aa1b7347e18032122b423fa683bf749e9df025491d11e0091fb",
  "examples/phase4/board/arrival/logs/附件/return.md": "fdecad4d5a3f8ba7f99cefd597b5c0565bc8711e2b66b1e726908110dd2bf36b",
  "examples/phase4/board/expected.json": "86a31ecf221f2bf901ff5d0ca7928977aa9788f9c1c5589cb1970a287ee816cf",
  "examples/phase4/board/records-first.json": "6094e0061b79e9cfb4150390ac9802e62024127008fe1c771aae3a64d1d1b5a1",
  "examples/phase4/board/records-now.json": "921aba7d9914a6c02356c285cfeda13a27d84ae3269cbe04f41711e18c178dd6",
  "examples/phase4/board/views/first.html.txt": "cb98515eee5ab2eaacabeab783b1ee8d64b28a5942b633ab98d753be5a61b139",
  "examples/phase4/board/views/rebuilt.html.txt": "6caaa0269e1cc2fdfc37cf6b29ccf23bcf03d72d25ab149c12df45606c51b7c9",
  "examples/phase4/trace/project/code/C14.md": "60c1413861975266cdcc1549cbda911d1662b69b307f5365406a4762085b05be",
  "examples/phase4/trace/project/code/附件/job.json": "ceaed963ae673439967405f5e4f284525b8f64a070e10c3bd19e4dd7b338c8bd",
  "examples/phase4/trace/project/code/附件/r2/route.sql": "a13fe5e485428348d1aef22ae1ddb68b72934cf55324485b8ed271f83343c431",
  "examples/phase4/trace/project/data/D14.md": "97265a7d722136e8d9f5b4c30d6039749e580942c839c0a08f76de3ddd8c6b49",
  "examples/phase4/trace/project/data/附件/catalog.md": "6f3a64da1466253fa29c2834925e6a46f11c43ebb8723289e612dd88d2f4e99e",
  "examples/phase4/trace/project/data/附件/east/routes.csv": "01a336e138e089cef1b1bc731f22d3f3ba848d24b98d0ac1b07144888434d5ea",
  "examples/phase4/trace/project/evaluation/E14.md": "c886f3e4236ddb570b176fabd12cc56e79635aaf0b1ab4be5204aacd940207c5",
  "examples/phase4/trace/project/evaluation/附件/archive.json": "a84c3982c396899b4209442577c68e8454a29a3c961818ccb4d796258a7ca6f9",
  "examples/phase4/trace/project/files.json": "013b816eaededd430bcf469740564f6519c1aec1098f1c52105f64d9fdfa21e4",
  "examples/phase4/trace/project/logs/L14.md": "4a45bdf5d7de9bd8c4ef9c4b5061f7de91291a0f183b2f28d40f29d606c99ddc",
  "examples/phase4/trace/project/logs/附件/run.json": "cbab935bc5e29b394b8ac4393d0adc7a62a90e2cf438e2052a500a100f5261e2",
  "examples/phase4/trace/project/memory/M14.md": "6719f1a84bb641bb6de1f97b0cfef1edc949be989eeebd38c6c7fa23045bc055",
  "tools/phase4/check_scope.py": "2d2c2ca6a485ff995eee43a563de3f9e1ce17cdcd53d9a31c2bd077451f4aedd",
  "tools/source_diff.py": "08c0e6b870c01c6486348dafab87e5c6102fbc755c49ceba99c317ee9f3ab7ae"
}


def require(ok, what):
    if not ok:
        raise ValueError(what)


def source(name):
    p = BASE / name
    for node in [*reversed(p.parents), p]:
        st = node.lstat()
        require(not stat.S_ISLNK(st.st_mode) and not getattr(st, "st_file_attributes", 0) & 1024,
                "输入有链接或重解析点 " + name)
    require(stat.S_ISREG(st.st_mode) and st.st_nlink == 1, "需要独立普通文件 " + name)
    raw = p.read_bytes()
    require(sha256(raw).hexdigest() == PINS[name], "样件或工具版本不符 " + name)
    return raw


def copy_one(dest, name, data):
    target = dest / name
    require(target.resolve().is_relative_to(dest.resolve()), "目标范围有误")
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as f:
        f.write(data)


def files_under(folder):
    # 只在本次新建的演练副本内核查路径集合。
    return {p.relative_to(folder).as_posix(): p.read_bytes()
            for p in sorted(folder.rglob("*")) if p.is_file()}


def run(base, samples):
    work = base / "新目录"
    checks = []
    for name, raw in samples.items():
        if name.startswith("tools/"):
            copy_one(base, name, raw)
        elif name.startswith(TRACE):
            copy_one(work, name[len(TRACE):], raw)
    for name in ("records-first.json", "records-now.json", "views/first.html.txt", "views/rebuilt.html.txt"):
        copy_one(work, name, samples[BOARD + name])

    def probe(tag, folder, args, expected):
        proc = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(base / TOOL), *args],
                              cwd=folder, encoding="utf-8", capture_output=True, timeout=30)
        require(not proc.stderr and proc.returncode == expected[-1], tag + " 退出码异常")
        result = json.loads(proc.stdout)
        key = "received" if args[0] == "board" else "read"
        observed = [result[k] for k in ("listed", key, "compared", "matched")] + [proc.returncode]
        require(observed == expected, tag + " 覆盖或比对数异常 " + str(observed))
        checks.append(dict(stage=tag, mode=args[0], expected=expected, actual=observed))
        return result

    full = [4, 4, 4, 4, 0]
    first = [5, 5, 5, 5, 0]
    latest = [7, 7, 7, 7, 0]
    old_page = "views/first.html.txt"
    new_page = "views/rebuilt.html.txt"

    def stage(tag, records, page, board_counts, file_counts):
        view = probe(tag, work, ["board", records, page], board_counts)
        files = probe(tag, work, ["files", "files.json"], file_counts)
        return view, files

    _, before = stage("首查", "records-first.json", old_page, first, [4, 3, 3, 3, 1])
    require([v["status"] for v in before["items"]] == ["match"] * 3 + ["missing"], "首查缺件错误")
    for event in ("arrival", "amend"):
        prefix = BOARD + event + "/"
        for name, data in samples.items():
            if name.startswith(prefix):
                copy_one(work, name[len(prefix):], data)
        if event == "arrival":
            stage("只补文件", "records-first.json", old_page, first, full)
    stale, _ = stage("订正后读旧页", "records-now.json", old_page, [7, 5, 5, 5, 1], full)
    unseen = [r["id"] for r in stale["items"] if r["presence"] == "unlisted"]
    require(unseen == ["L15", "M15"] and stale["issue_count"] == 0, "旧页缺项有误")
    updated, _ = stage("换读新版留存页", "records-now.json", new_page, latest, full)
    records = {r["id"]: r for r in updated["actual"]}
    require("M14" in records and records["M15"]["refs"] == ["M14", "L15", "D14"], "订正关系有误")

    # 数据手算与按清单恢复是两个不同的检查。
    manifest = json.loads(samples[TRACE + "files.json"])["files"]
    job = json.loads(samples[TRACE + "code/附件/job.json"])
    rows = list(csv.DictReader(StringIO(samples[TRACE + job["input"]].decode("utf-8"))))
    valid = [r for r in rows if all(r[k] != job["null_token"] for k in job["integer_fields"])]
    old, new = [sum(int(r[k]) for r in valid) for k in ("old_m", "new_m")]
    require((len(rows), len(valid), old, new) == (6, 4, 100, 88), "有效范围或总数不符")
    mean = (old - new) / len(valid)
    result = f"pairs,old_sum_m,new_sum_m,mean_saved_m\n{len(valid)},{old},{new},{mean:.1f}\n"
    require(result.encode() == (work / job["output"]).read_bytes(), "报表与复算不一致")

    backup = base / "留存"
    recovery = base / "恢复"
    target = recovery / "items"
    target.mkdir(parents=True)
    expected = samples[BOARD + "expected.json"]
    require(json.loads(expected)["files"] == [dict(r, path="items/" + r["path"]) for r in manifest],
            "恢复预期与首查清单不一致")
    copy_one(recovery, "expected.json", expected)
    for row in manifest:
        copy_one(backup, row["path"], (work / row["path"]).read_bytes())
    command = ["files", "expected.json"]
    require(not list(target.iterdir()), "恢复目录应为空")
    probe("恢复前", recovery, command, [4, 0, 0, 0, 1])
    for row in manifest:
        copy_one(target, row["path"], (backup / row["path"]).read_bytes())
    probe("恢复后", recovery, command, full)
    got = files_under(target)
    require(set(got) == {r["path"] for r in manifest} and got == files_under(backup), "恢复集合或字节有误")
    # 增加一件，演示清单成功与整个目录相符的区别。原有四件不变。
    extra = "另组/report.csv"
    copy_one(target, extra, b"other\n")
    probe("多出一件", recovery, command, full)
    require(set(files_under(target)) - set(got) == {extra}, "未发现多出的文件")
    return dict(checks=checks, absent_from_old_page=unseen,
                planning=dict(orders=len(rows), pairs=len(valid), old_m=old, new_m=new, mean_saved_m=mean),
                restored=[dict(path=k, bytes=len(raw), sha256=sha256(raw).hexdigest()) for k, raw in got.items()],
                extra_detected_by_inventory=extra, generated_pages=False, executed_query=False)


def main():
    samples = {k: source(k) for k in PINS}
    with TemporaryDirectory(prefix="书库 回放 ", dir=HERE) as temp:
        result = run(Path(temp).resolve(), samples)
    require(all(source(k) == v for k, v in samples.items()), "原件有变化")
    result["unchanged"] = True
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        print("演练停止，" + str(exc), file=sys.stderr)
        sys.exit(1)
