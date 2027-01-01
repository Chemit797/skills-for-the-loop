"""Read local Markdown case cards. No network, cache, writes or command execution."""
import argparse
import json
import os
from pathlib import Path
import re
import sys

DEFAULT = "./competition-kb"
STAGES = ("handoff", "validation", "anomaly", "plateau", "selection")
HEADER = re.compile(r"^## ([A-Z]+-\d+) (.+)$", re.M)
def load_aliases(root: Path) -> dict[str, list[str]]:
    """Load optional project aliases from <kb_root>/aliases.json."""
    alias_file = root / "aliases.json"
    if not alias_file.is_file():
        return {}
    try:
        data = json.loads(alias_file.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {str(k).lower(): [str(v).lower() for v in vals] for k, vals in data.items() if isinstance(vals, list)}
    except (OSError, json.JSONDecodeError):
        pass
    return {}


ALIASES: dict[str, list[str]] = {}
SYNONYMS = {
    "交叉验证": "cv", "cross validation": "cv", "交叉校验": "cv",
    "泄露": "泄漏", "leakage": "泄漏", "数据穿越": "泄漏", "漂移": "域偏移",
    "proxy": "代理", "ranking": "排序", "头几名": "头部", "头部相关": "头部 相关性",
    "提交状态": "回执", "submission": "提交", "quota": "额度", "超时": "截止",
    "handoff": "交接", "race condition": "并发", "撞车": "撞号", "文件夹": "目录",
    "cache": "缓存", "export": "导出", "deadline": "截止", "selection": "终选",
    "recall": "召回", "checkpoint": "权重", "ensemble": "融合",
}


def read_cards(root):
    seen = set()
    for f in sorted((root / "cases").glob("*.md")):
        if f.is_symlink() or not f.resolve().is_relative_to(root):
            continue
        doc = f.read_text(encoding="utf-8-sig").replace("  \n", "\n")
        body, sep, _ = doc.partition("\n## 证据索引")
        heads = list(HEADER.finditer(body))
        if not sep or not heads:
            raise ValueError(f"{f.name} 缺少案例或证据索引")
        for i, m in enumerate(heads):
            ident, title = m.groups()
            section = body[m.end(): heads[i+1].start() if i+1 < len(heads) else None].strip()
            if ident in seen:
                raise ValueError(f"重复编号 {ident}")
            seen.add(ident)
            meta, _, content = section.partition("\n\n")
            stage, _, tags = meta.partition("\n线索 ")
            stages = stage.removeprefix("阶段 ").split()
            if not tags or not stages or not set(stages).issubset(STAGES) or "**依据**" not in content or "**下次怎么判**" not in content:
                raise ValueError(f"{f.name} {ident} 字段不完整")
            yield dict(id=ident, title=title, project=f.stem, stages=stages,
                       tags=tags.split(), content=content, path=str(f),
                       line=doc.count("\n", 0, m.start())+1)


def contains(q, word):
    word = word.casefold()
    if re.fullmatch(r"t[123][ab]?", word):
        return re.search(r"(?<![a-z0-9])" + word + r"(?![a-z0-9])", q) is not None
    if word.isascii():
        return re.search(r"(?<![a-z0-9])" + re.escape(word) + r"(?![a-z0-9])", q) is not None
    return word in q


def lookup(cards, query="", stage=None, project=None):
    q = query.casefold().strip()
    ids = set(re.findall(r"[a-z]+-\d+", q)) if re.fullmatch(r"[a-z]+-\d+(?:[ ,]+[a-z]+-\d+)*", q) else set()
    projects = {p for p, terms in ALIASES.items() if any(contains(q, term) for term in terms)}
    expanded = q + " " + " ".join(v for w,v in SYNONYMS.items() if contains(q,w))
    terms = re.findall(r"[\u4e00-\u9fff]{2,}|[a-z0-9][a-z0-9_.-]+", expanded)
    ranked = []
    for c in cards:
        if project and project != c["project"] or stage and stage not in c["stages"]:
            continue
        if ids and c["id"].casefold() not in ids:
            continue
        words = [w for w in c["tags"] if contains(expanded,w) and w.casefold() not in ALIASES]
        exact = contains(q, c["id"])
        name = c["project"] in projects
        direct = [w for w in terms if contains((c["title"]+" "+c["content"]).casefold(),w)]
        if q and not (words or direct or exact or name):
            continue
        score = 100*exact + 8*name + sum(min(len(w),6)+2 for w in words) + len(direct)
        ranked.append((-score,c["id"],c))
    return [item[-1] for item in sorted(ranked)]


def main():
    if hasattr(sys.stdout,"reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("query", nargs="?", default="")
    ap.add_argument("--stage",choices=STAGES)
    ap.add_argument("--project", help="案例文档文件名，不含 .md")
    ap.add_argument("--root", type=Path, default=Path(os.environ.get("KAGGLE_EXPERIENCE_HOME",DEFAULT)))
    ap.add_argument("--limit", type=int, default=3)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--list", action="store_true",help="列出所有匹配的标题和编号")
    a=ap.parse_args()
    if a.limit < 1 or not (a.query.strip() or a.stage or a.project or a.list):
        ap.error("请输入查询词、阶段、项目或 --list，且 limit 必须为正")
    try:
        root = a.root.resolve()
        cards = list(read_cards(root))
        if not cards:
            raise ValueError("无可读案例")
    except (ValueError,OSError) as exc:
        print("经验库不可用，请检查目录或格式。"+str(exc),file=sys.stderr)
        return 2
    hits=lookup(cards,a.query,a.stage,a.project)
    results = hits if a.list else hits[:a.limit]
    if a.json:
        print(json.dumps(results,ensure_ascii=False))
    elif not results:
        print("未找到匹配案例。请按当前赛题证据判断。")
    else:
        for c in results:
            print(f"{c['id']} {c['title']}  [{c['project']}]")
            if not a.list:
                print(f"{c['content']}\n{c['path']}  第 {c['line']} 行\n")
    return 0


if __name__=="__main__":
    raise SystemExit(main())
