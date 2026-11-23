# -*- coding: utf-8 -*-
"""分析 infra 列表 JSON 结构, 输出聚合统计到 output/infra_stats.json."""
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "output" / "infra_64c413bd_room_dd48829c_292.json"
OUT = ROOT / "output" / "infra_stats.json"


def type_name(v):
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "boolean"
    if isinstance(v, int):
        return "integer"
    if isinstance(v, float):
        return "number"
    if isinstance(v, str):
        return "string"
    if isinstance(v, list):
        return "array"
    if isinstance(v, dict):
        return "object"
    return type(v).__name__


def sample(v):
    s = json.dumps(v, ensure_ascii=False)
    return s if len(s) <= 80 else s[:77] + "..."


def field_stats(rows):
    """逐字段统计: 类型/出现率/空值率/示例/嵌套子字段"""
    total = len(rows)
    stats = []
    keys = []
    for r in rows:
        for k in r.keys():
            if k not in keys:
                keys.append(k)

    for k in keys:
        present = [r[k] for r in rows if k in r]
        non_null = [v for v in present if v is not None]
        types = Counter(type_name(v) for v in present)
        item = {
            "field": k,
            "types": dict(types),
            "present": len(present),
            "present_rate": round(len(present) / total, 4),
            "null_count": total - len(non_null),
            "null_rate": round((total - len(non_null)) / total, 4),
            "sample": sample(non_null[0]) if non_null else None,
        }
        # 嵌套对象展开
        if non_null and isinstance(non_null[0], dict):
            sub_keys = []
            for v in non_null:
                for sk in v.keys():
                    if sk not in sub_keys:
                        sub_keys.append(sk)
            subs = []
            for sk in sub_keys:
                vals = [v.get(sk) for v in non_null if isinstance(v, dict)]
                non_null_sub = [x for x in vals if x is not None]
                uniq = len(set(json.dumps(x, ensure_ascii=False) for x in non_null_sub))
                subs.append({
                    "field": sk,
                    "types": dict(Counter(type_name(x) for x in vals)),
                    "null_count": len(vals) - len(non_null_sub),
                    "null_rate": round((len(vals) - len(non_null_sub)) / len(vals), 4),
                    "distinct": uniq,
                    "sample": sample(non_null_sub[0]) if non_null_sub else None,
                })
            item["children"] = subs
        # 区分度
        if non_null and not isinstance(non_null[0], (dict, list)):
            item["distinct"] = len(set(json.dumps(v, ensure_ascii=False) for v in non_null))
        stats.append(item)
    return stats


def distinct_counter(rows, key):
    c = Counter()
    for r in rows:
        v = r.get(key)
        if isinstance(v, dict):
            v = v.get("name")
        c[v] += 1
    return [{"name": k, "count": v} for k, v in c.most_common()]


def naming_info(rows):
    """解析命名前缀/机柜分组.
    规则命名: IT201-<列 A-D><柜号 02-14>-PDU-<侧 A/B>
    特殊批次: 000-PWM1028MAN-*
    """
    pattern_it = re.compile(r"^(IT\d+)-([A-D])(\d{2})-PDU-([AB])$")
    column = Counter()
    rack_no = Counter()
    side = Counter()
    room_prefix = Counter()
    batch_prefix = Counter()
    unmatched = []
    for r in rows:
        n = r.get("name", "")
        m = pattern_it.match(n)
        if m:
            room_prefix[m.group(1)] += 1
            column[m.group(2)] += 1
            rack_no[m.group(3)] += 1
            side[m.group(4)] += 1
        else:
            parts = n.split("-")
            batch_prefix[parts[0] if parts else n] += 1
            unmatched.append(n)
    return {
        "it_pattern_count": sum(column.values()),
        "special_batch_count": sum(batch_prefix.values()),
        "room_prefix": [{"name": k, "count": v} for k, v in room_prefix.most_common()],
        "column": [{"name": k, "count": v} for k, v in sorted(column.items())],
        "rack_no": [{"name": k, "count": v} for k, v in sorted(rack_no.items())],
        "side": [{"name": k, "count": v} for k, v in sorted(side.items())],
        "special_batch_prefix": [{"name": k, "count": v} for k, v in batch_prefix.most_common()],
        "special_names": unmatched,
    }


def main():
    payload = json.loads(SRC.read_text(encoding="utf-8"))
    rows = payload["data"]
    total = payload.get("total")
    server_total = payload.get("serverTotal")

    names = [r["name"] for r in rows]
    guids = [r["guid"] for r in rows]
    dup_names = {k: v for k, v in Counter(names).items() if v > 1}
    dup_guids = {k: v for k, v in Counter(guids).items() if v > 1}

    sorted_ok = rows == sorted(rows, key=lambda r: (r["name"], r["guid"]))

    stats = {
        "source_file": str(SRC),
        "top_level": {
            "type": type(payload).__name__,
            "keys": list(payload.keys()),
            "data_type": type(rows).__name__,
            "records": len(rows),
            "total": total,
            "serverTotal": server_total,
            "has_pagination": total is not None,
            "page_size": len(rows),
            "sorted_by_name_guid_asc": sorted_ok,
        },
        "fields": field_stats(rows),
        "dimensions": {
            "status": distinct_counter(rows, "status"),
            "vendor": distinct_counter(rows, "vendorId"),
            "model": distinct_counter(rows, "modelId"),
            "spec": distinct_counter(rows, "specId"),
            "category": distinct_counter(rows, "categoryId"),
            "building": distinct_counter(rows, "buildingGuid"),
            "room": distinct_counter(rows, "roomGuid"),
            "powerLine": distinct_counter(rows, "powerLine"),
            "tag": distinct_counter(rows, "tag"),
            "creator": distinct_counter(rows, "creatorId"),
            "modifier": distinct_counter(rows, "modifiedId"),
        },
        "naming": naming_info(rows),
        "quality": {
            "duplicate_names": dup_names,
            "duplicate_guids": dup_guids,
            "vendor_uninitialized": sum(1 for r in rows if (r.get("vendorId") or {}).get("name") == "未初始化"),
            "model_uninitialized": sum(1 for r in rows if (r.get("modelId") or {}).get("name") == "未初始化"),
            "spec_null": sum(1 for r in rows if r.get("specId") is None),
            "status_vendor_crosstab": {},
        },
    }

    # status × 厂商/型号 交叉表
    cross = defaultdict(Counter)
    for r in rows:
        vendor = (r.get("vendorId") or {}).get("name")
        cross[str(r.get("status"))][vendor] += 1
    stats["quality"]["status_vendor_crosstab"] = {
        k: dict(v) for k, v in cross.items()
    }

    # 精简明细行 (用于 HTML 表格)
    pattern_it = re.compile(r"^(IT\d+)-([A-D])(\d{2})-PDU-([AB])$")
    detail = []
    for r in rows:
        name = r.get("name") or ""
        m = pattern_it.match(name)
        detail.append({
            "name": name,
            "guid": r.get("guid"),
            "status": r.get("status"),
            "vendor": (r.get("vendorId") or {}).get("name"),
            "model": (r.get("modelId") or {}).get("name"),
            "spec": (r.get("specId") or {}).get("name"),
            "category": (r.get("categoryId") or {}).get("name"),
            "categoryId": (r.get("categoryId") or {}).get("id"),
            "building": (r.get("buildingGuid") or {}).get("name"),
            "room": (r.get("roomGuid") or {}).get("name"),
            "powerLine": r.get("powerLine"),
            "tag": r.get("tag"),
            "column": m.group(2) if m else "特殊批次(000)",
            "rackNo": m.group(3) if m else "-",
            "side": m.group(4) if m else r.get("powerLine"),
            "gmtCreate": r.get("gmtCreate"),
        })
    stats["detail"] = detail

    OUT.write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"written: {OUT} ({OUT.stat().st_size} bytes)")
    print(json.dumps(stats["top_level"], ensure_ascii=False, indent=2))
    print("\nfields:")
    for f in stats["fields"]:
        extra = f" distinct={f.get('distinct')}" if "distinct" in f else ""
        print(f"  {f['field']:<14} {str(f['types']):<24} null={f['null_rate']:.0%}{extra}")
    print("\ndimensions:")
    for k, v in stats["dimensions"].items():
        print(f"  {k}: {[(x['name'], x['count']) for x in v[:6]]}")
    print("\nnaming:", json.dumps(stats["naming"], ensure_ascii=False))
    print("\nquality:", json.dumps({k: v for k, v in stats["quality"].items()}, ensure_ascii=False, indent=2)[:1200])


if __name__ == "__main__":
    main()
