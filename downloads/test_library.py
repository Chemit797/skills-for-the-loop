"""对已核的本地完整副本做合成反例。只在脚本同级临时目录造件，校验器须另备。"""

import argparse
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZipInfo


HERE = Path(__file__).resolve().parent
OPTIONS = ["-I", "-B", "-X", "utf8"]
START = "START.md"
CAT = "catalog.json"


def require(ok, reason):
    if not ok:
        raise AssertionError(reason)


def encoded(data):
    return (json.dumps(data, ensure_ascii=False, indent=2)+"\n").encode()


def digest(raw):
    return sha256(raw).hexdigest()


def changed(data):
    return bytes([data[0] ^ 1]) + data[1:]


def write(folder, name, data):
    p = folder / name
    require(p.resolve().is_relative_to(folder.resolve()), "夹具路径越界")
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("xb") as f:
        f.write(data)


def snapshot(folder):
    return {p.relative_to(folder).as_posix():digest(p.read_bytes()) if p.is_file() else None
            for p in sorted(folder.rglob("*"))}


def launch(tool, cwd, args):
    return subprocess.run([sys.executable, *OPTIONS, str(tool), *args], cwd=cwd, encoding="utf-8",
                          capture_output=True, stdin=subprocess.DEVNULL, timeout=60)


def fixtures(tool, normal):
    cases = []
    original = json.loads(normal[CAT])

    def case(tag, label, code, expect, *, replace=None, omit=None, add_dir=None, extra=None,
             json_edit=None, refresh=False, zip_edit=None, pin=None):
        files = normal.copy()
        files.update(replace or {})
        if omit:
            del files[omit]
        files.update(extra or {})
        source = files if refresh else normal
        doc = dict(files=[dict(path=k, bytes=len(v), sha256=digest(v)) for k,v in sorted(source.items())])
        if json_edit:
            json_edit(doc["files"])
        with TemporaryDirectory(dir=HERE, prefix="反例 核对 ") as t:
            home = Path(t)
            folder = home / "副本"
            folder.mkdir()
            for name, raw in files.items():
                write(folder, name, raw)
            if add_dir:
                (folder/add_dir).mkdir()
            args = ["--manifest", "list.json", "--folder", "副本"]
            if zip_edit:
                name = "本地.zip"
                with ZipFile(home/name, "x") as z:
                    for k,v in sorted(zip_edit(files).items()):
                        info = ZipInfo(k, (2026, 12, 28, 0, 0, 0))
                        info.create_system = 0
                        z.writestr(info, v)
                raw = (home/name).read_bytes()
                doc.update(archive=name, bytes=len(raw), sha256=digest(raw), root="")
                args += ["--archive", name]
            if pin:
                args += ["--manifest-sha256", pin]
            write(home, "list.json", encoded(doc))
            before = snapshot(home)
            p = launch(tool, home, args)
            require(before == snapshot(home), tag+" 修改了输入")
            require(p.returncode == code and "Traceback" not in p.stderr, tag+f" 实际退出 {p.returncode}")
            if code == 2:
                require(not p.stdout and expect in p.stderr, tag+" 未按约定拒绝")
                actual = dict(stderr=p.stderr.strip().splitlines()[-1], stdout="")
            else:
                result = json.loads(p.stdout)
                require(not p.stderr and not result["pin_checked"], tag+" 错认外部信任")
                require(all(item in result["issues"] for item in expect)
                        and bool(result["issues"]) == bool(code), tag+" 诊断与预期不同")
                actual = {k:result[k] for k in ("listed", "received", "matched", "archive", "issues")}
            cases.append(dict(case=tag, input=label, args=args, expected_exit=code, exit=p.returncode,
                              expected=expect, actual=actual, unchanged=True))

    case("N01", "无外部摘要，只核所给清单和模块基线", 0, [])
    case("N02", "无顶层前缀的 ZIP", 0, [], zip_edit=lambda f:f)
    for tag, key, missing in (("A01", "FEATHER-LICENSE.txt", True), ("A02", "LUCIDE-LICENSE.txt", False)):
        case(tag, "许可文本缺失" if missing else "许可文本改动", 1, [["notice_version", key]],
             omit=key if missing else None, replace=None if missing else {key:changed(normal[key])}, refresh=True)
    case("F01", "少一件", 1, [["missing", "phase3/START.md"]], omit="phase3/START.md")
    case("F02", "多文件", 1, [["extra", "extra.txt"]], extra={"extra.txt":b"unlisted"})
    case("F03", "多空目录", 1, [["extra_directory", "new"]], add_dir="new")
    path = "phase3/START.md"
    case("F04", "同长改一个字节", 1, [["content", path],["module_version","phase3"]],
         replace={path:changed(normal[path])})
    case("F05", "拿另一模块同名文件覆盖，重算所给清单", 1, [["module_version","phase3"]],
         replace={path:normal["phase4/START.md"]}, refresh=True)
    for i,path in enumerate(("phase4/tools/source_diff.py", "information/templates/source-record.md",
                             "logs-memory/tools/README.md"), 1):
        case(f"D0{i}", "三组共同副本各单处漂移，重算所给清单", 1, [["shared_version",path]],
             replace={path:changed(normal[path])}, refresh=True)
    dep = "phase4/tools/source_diff.py"
    case("D04", "漏装随包依赖，即使清单同步删项", 1, [["bundled_file",dep],["shared_version",dep]],
         omit=dep, refresh=True)
    case("D05", "缺单件工具", 1, [["missing","logs-memory/tools/logs-memory/check_file.py"]],
         omit="logs-memory/tools/logs-memory/check_file.py")
    case("P01", "文件大小写冲突", 2, "文件重复", json_edit=lambda r:r.append(dict(r[0],path="start.MD")))
    case("P02", "目录分段大小写冲突", 2, "目录拼写",
         json_edit=lambda r:r.append(dict(r[0],path="Phase4/other.txt")))
    case("P03", "文件与父目录同名", 2, "目录冲突", json_edit=lambda r:r.append(dict(r[0],path="phase4")))
    case("P04", "清单路径越界", 2, "条目无效", json_edit=lambda r:r.append(dict(r[0],path="../outside")))
    case("P05", "清单重复列同一件", 2, "文件重复", json_edit=lambda r:r.append(r[-1]))
    case("P06", "清单空集合", 2, "缺有效", json_edit=lambda r:r.clear())
    case("P07", "给错独立摘要", 2, "清单与指定版本", pin="0"*64)
    case("P08", "ZIP 成员越界，只验不解压", 2, "非法路径", zip_edit=lambda f:f|{"../x":b"outside"})
    case("P09", "ZIP 多件，文件夹未变", 1, [["archive_extra","extra.txt"]],
         zip_edit=lambda f:f|{"extra.txt":b"more"})
    case("P10", "ZIP 同长错件，重算 ZIP 摘要", 1, [["archive_content",START]],
         zip_edit=lambda f:f|{START:changed(f[START])})
    case("L01", "首页有断引用", 1, [["link",START,"absent.md"],["entry",START]],
         replace={START:normal[START]+b"\n[broken](absent.md)\n"}, refresh=True)
    case("L02", "首页错绑另一个存在的同名目标", 1, [["entry",START]],
         replace={START:normal[START].replace(b"phase4/START.md",b"phase3/START.md")}, refresh=True)
    path = "information/examples/harbor/first.json"
    d = json.loads(normal[path])
    d["rows"][1]["local"] = "repo/reports/README.md"
    case("L03", "快照同名文件错绑", 1,
         [["snapshot_local",path,2,"information/examples/harbor/repo/reports/README.md"]],
         replace={path:encoded(d)}, refresh=True)
    views = "phase4/examples/phase4/board/views/"
    case("L04", "用旧留存页覆盖新版并重算清单", 1, [["module_version","phase4"]],
         replace={views+"rebuilt.html.txt":normal[views+"first.html.txt"]}, refresh=True)

    def field(tag, label, table, key, attr, value):
        cat = deepcopy(original)
        def key_of(r):
            if table == "modules":
                return (r["id"],)
            return (r["module"], r["name"] if table == "external" else r["id"])
        row = next(r for r in cat[table] if key_of(r) == key)
        row[attr] = value
        case(tag, label, 1, [["catalog_field",table,*key,attr]], replace={CAT:encoded(cat)}, refresh=True)

    field("C01", "模块入口指向同名邻包", "modules", ("phase4",), "entry", "phase3/START.md")
    field("C02", "同版副本路径混用", "assets", ("logs-memory","source-diff"), "path", "information/tools/source_diff.py")
    field("C03", "丢运行要求", "assets", ("phase3","p3-compare"), "runtime", None)
    field("C04", "删随包文件声明", "assets", ("phase4","p4-scope"), "bundled_files", [])
    field("C05", "清除单件工具的依赖", "assets", ("logs-memory","check-file"), "depends_on", [])
    field("C06", "把可选项改作必需", "external", ("phase4","studio"), "required", True)
    field("C07", "错借其他模块资产", "actions", ("information","INF-04"), "asset_refs",
          ["logs-memory/tools/source_diff.py"])
    field("C08", "近似名称擅自替换", "assets", ("phase4","p4-source"), "optional",
          ["p4-record","p4-scope","source-record","p3-card"])
    cat = deepcopy(original)
    cat["assets"].append(cat["assets"][0])
    case("C09", "同模块内资产号重复", 1, [["catalog_duplicate","assets"]], replace={CAT:encoded(cat)}, refresh=True)
    cat = deepcopy(original)
    cat["actions"][0]["original_name"] = "改名"
    case("C10", "覆盖原始动作名", 1, [["original_names",CAT]], replace={CAT:encoded(cat)}, refresh=True)
    return cases


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verifier", required=True, type=Path, help="已核准的外置校验程序")
    cli.add_argument("--folder", required=True, type=Path, help="获准的原样完整目录")
    cli.add_argument("--manifest", required=True, type=Path, help="外置清单")
    args = cli.parse_args()
    tool, folder, manifest = (p.absolute() for p in (args.verifier, args.folder, args.manifest))
    require(not HERE.is_relative_to(folder), "请把测试脚本放在被核目录外")
    command = ["--folder", str(folder), "--manifest", str(manifest)]
    before = launch(tool, HERE, command)
    require(before.returncode == 0 and not before.stderr, "基准版本校验未通过，未建反例")
    normal = {}
    for r in json.loads(manifest.read_text("utf-8-sig"))["files"]:
        key = r["path"]
        path = (folder/key).resolve()
        require(path.is_relative_to(folder.resolve()), "路径越界")
        raw = path.read_bytes()
        require(digest(raw) == r["sha256"].lower(), "输入变化")
        normal[key] = raw
    require(len(normal) == 162, "需要完整的 2026-12-28 公开版")
    cases = fixtures(tool, normal)
    after = launch(tool, HERE, command)
    require(after.returncode == 0 and before.stdout == after.stdout and not after.stderr, "输入复核差异")
    print(json.dumps(dict(passed=len(cases), skipped=[], unchanged=True, cases=cases), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
