"""按给定口径复算一对读数和本表名次，只从标准输入读取一份 UTF-8 JSON。"""
from decimal import Decimal, ROUND_HALF_EVEN, ROUND_HALF_UP, localcontext
import json
import re
import sys


KEYS = ("panel", "metric", "unit", "scope", "rule")
ROUNDING = {"half_up": ROUND_HALF_UP, "half_even": ROUND_HALF_EVEN}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def unique(pairs):
    result = dict(pairs)
    require(len(pairs) == len(result), "JSON 字段重复")
    return result


def invalid_constant(_):
    raise ValueError("不接受非有限数值")


def label(value):
    return isinstance(value, str) and value.isprintable() and value.strip() == value and bool(value)


def number(text):
    if text is None:
        return None
    require(isinstance(text, str) and re.fullmatch(r"-?[0-9]{1,30}(?:\.[0-9]{1,18})?", text),
            "分数须用普通十进制字符串，整数最多 30 位，小数最多 18 位")
    return Decimal(text)


def render(x):
    return format(x if x else abs(x), "f")


def calculate(data):
    fields = {"basis", "versions", "pair", "direction", "places", "rounding", "rows"}
    require(type(data) is dict and data.keys() == fields, "顶层字段不齐或有未知字段")
    basis, versions, pair = data["basis"], data["versions"], data["pair"]
    direction, places, rounding = data["direction"], data["places"], data["rounding"]
    require(type(basis) is dict and set(basis) == set(KEYS) and all(map(label, basis.values())), "basis 不完整")
    require(type(versions) is dict and all(label(k) and label(v) for k, v in versions.items()), "versions 无效")
    require(type(pair) is list and len(pair) == 2 and pair[0] != pair[1]
            and all(label(k) and k in versions for k in pair), "pair 须为两个不同的计划条目标识")
    require(direction in ("higher", "lower"), "direction 需为 higher 或 lower")
    require(type(places) is int and 0 <= places <= 18 and label(rounding) and rounding in ROUNDING,
            "places 需为 0 至 18，rounding 需为 half_up 或 half_even")
    require(type(data["rows"]) is list, "rows 须为数组")
    step = Decimal(1).scaleb(-places)

    def rounded(x):
        return x.quantize(step, rounding=ROUNDING[rounding])

    seen, raw, shown, excluded = set(), {}, {}, {}
    for i, row in enumerate(data["rows"], 1):
        require(type(row) is dict and row.keys() <= {"id", "version", "basis", "eligible", "state", "raw", "display"}
                and label(row.get("id")), f"第 {i} 行缺标识或字段错误")
        key = row["id"]
        require(key not in seen, f"第 {i} 行条目标识重复，先核对导出与回执")
        seen.add(key)
        observed = row.get("basis", {})
        require(type(observed) is dict and set(observed) <= set(KEYS), f"第 {i} 行 basis 错误")
        require(all(x is None or label(x) for x in [row.get("version"), *observed.values()]),
                f"第 {i} 行版本或口径须为有效字符串")
        require(row.get("eligible") is None or type(row["eligible"]) is bool, f"第 {i} 行 eligible 错误")
        require(row.get("state") in ("visible", "hidden", "missing", None), f"第 {i} 行 state 错误")
        reasons = []
        if key not in versions:
            reasons.append("unplanned")
        elif not label(row.get("version")):
            reasons.append("missing_version")
        elif row["version"] != versions[key]:
            reasons.append("wrong_version")
        for field in KEYS:
            if not label(observed.get(field)):
                reasons.append("missing_" + field)
            elif observed[field] != basis[field]:
                reasons.append("wrong_" + field)
        if row.get("eligible") is not True:
            reasons.append("ineligible" if row.get("eligible") is False else "unknown_eligibility")
        if row.get("state") != "visible":
            reasons.append(row.get("state") or "unknown_state")
        if reasons:
            excluded[key] = reasons
            continue
        original, display = number(row.get("raw")), number(row.get("display"))
        if display is not None:
            require(display.as_tuple().exponent == -places, f"第 {i} 行展示位数与 places 不符")
            if original is not None and rounded(original) != display:
                excluded[key] = ["display_mismatch"]
                continue
            shown[key] = display
        if original is None:
            excluded[key] = ["display_only" if display is not None else "missing_score"]
        else:
            raw[key] = original
    for key in versions:
        if key not in seen:
            excluded[key] = ["missing_row"]

    a, b = pair
    out = {k: data[k] for k in ("basis", "pair", "direction", "places", "rounding")}
    out.update(versions={k: versions[k] for k in pair}, rows=len(seen), denominator=len(raw),
               excluded=excluded, status="unavailable", raw_delta=None, rounded_delta=None,
               display_delta=None, raw_tie=None, ranks=None)
    if a in shown and b in shown:
        out.update(status="display_only", display_delta=render(shown[a] - shown[b]))
    if a in raw and b in raw:
        delta = raw[a] - raw[b]
        ranks = {}
        for key in pair:
            better = sum(x > raw[key] if direction == "higher" else x < raw[key] for x in raw.values())
            ranks[key] = {"rank": better + 1, "tie_count": sum(x == raw[key] for x in raw.values())}
        out.update(status="ok", raw_delta=render(delta), rounded_delta=render(rounded(delta)),
                   raw_tie=delta == 0, ranks=ranks)
    return out


def main():
    try:
        require(len(sys.argv) == 1, "不接收文件路径或选项，请从标准输入传入 JSON")
        data = json.loads(sys.stdin.buffer.read().decode("utf-8-sig"), object_pairs_hook=unique,
                          parse_constant=invalid_constant)
        with localcontext() as ctx:
            ctx.prec = 60
            out = calculate(data)
    except (ValueError, OSError, RecursionError) as error:
        print("输入无效，" + str(error), file=sys.stderr)
        return 2
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out["status"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
