"""D-close market breadth. This display-only layer never feeds a model or a ledger."""
from __future__ import annotations

import csv
import hashlib
import re
from collections import defaultdict

from . import source as s


def market(raw, d):
    """Count each closing limit-up once, including any consecutive board."""
    groups = defaultdict(list)
    seen = set()
    for r in s.records(raw):
        if r["trade_date"] != d:
            raise ValueError("mixed limit sessions")
        if r["limit_type"] != "U":
            continue
        code, name = r["ts_code"].strip(), r["industry"].strip()
        times = r["limit_times"].strip()
        if (code in seen or not re.fullmatch(r"[0-9]{6}\.(?:SH|SZ|BJ)", code)
                or name.lower() in {"", "-", "—", "未分类", "nan", "none", "null"} or len(name) > 32
                or not 0 < float(r["close"]) == float(r["up_limit"]) < float("inf")
                or (times and not re.fullmatch(r"[1-9][0-9]*(?:\.0+)?", times))):
            raise ValueError("invalid limit-up record")
        seen.add(code)
        groups[name].append((code, int(times.split(".")[0]) if times else None))
    if not seen:
        raise ValueError("no confirmed market pool")
    sectors = []
    for name, stocks in sorted(groups.items(), key=lambda p: (-len(p[1]), p[0])):
        sectors.append(dict(name=name, codes=sorted(c for c, _ in stocks),
                            run=sum(n is not None and n >= 2 for _, n in stocks),
                            pending=sum(n is None for _, n in stocks)))
    blob = hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()
    return dict(source_blob=blob, sectors=sectors)


def observation(day, read_at, source):
    # A broken optional feed cannot interrupt a ranking delivery.
    d = day["D"]
    try:
        raw = read_at(source, day["upstream_sha"], s.rawkey(d, "limit_list_d"))
        data = market(raw, d) if raw else None
        if data and {r["code"] for r in day["rows"]} <= {c for item in data["sectors"] for c in item["codes"]}:
            return data
    except (OSError, ValueError, KeyError, TypeError, AttributeError, csv.Error):
        pass
    print(f"::warning::DC30 industry heat unavailable for {d}")
    return None


def prior_point(d, snapshot, names):
    if not snapshot:
        return dict(D=d, source_blob=None, scores=None)
    sizes = {row["name"]: len(row["codes"]) for row in snapshot["sectors"]}
    peak = max(sizes.values())
    # Positive counts round half-up, with a floor of one. An absent sector
    # on an observed day has zero heat. An absent day remains a gap.
    return dict(D=d, source_blob=snapshot["source_blob"],
                scores={name: max(1, (200 * size + peak) // (2 * peak))
                        for name, size in sizes.items() if name in names})
