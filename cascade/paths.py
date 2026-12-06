"""Descriptive first-to-second limit-up path. Never an input to a frozen ranking."""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import urlopen

from . import source as s
from .ledger import date8

METHOD = "dc30-consecutive-board-v1"
BANDS = {"gap": (.005, 1), "first": (10., -1), "opens": (.5, -1), "seal": (.02, 1)}
PARTS = ("daily", "stk_limit", "limit_list_d")


def classify(a, b):
    observed = [(b[k] - a[k], band, sign) for k, (band, sign) in BANDS.items()
                if s.p.num(a.get(k)) is not None and s.p.num(b.get(k)) is not None]
    if len(observed) != 4:
        return "UNKNOWN", None, None, len(observed)

    def vote(scale):
        changes = [delta * sign for delta, band, sign in observed if abs(delta) >= band * scale - 1e-9]
        up, down = sum(x > 0 for x in changes), sum(x < 0 for x in changes)
        label = "MIXED" if up and down else "UP" if up >= 2 else "DOWN" if down >= 2 else "LIMITED"
        return label, up, down

    label, up, down = vote(1.)
    if any(vote(scale)[0] != label for scale in (.75, 1.25)):
        return "BOUNDARY", None, None, 4
    return label, up, down, 4


def _vintage(src, sha, key, prior_ids):
    """Read D metadata only from the commit recorded in its immutable list."""
    if sha == src.head or (key in prior_ids and prior_ids[key] == src.index.get(key)):
        data = src.read(key) if key in src.index else None
    else:
        # Local object when available. Scheduled shallow checkouts can fall back
        # to the same repository and immutable revision. Never substitute HEAD.
        try:
            data = s.git(src.path, "show", sha + ":" + key)
        except subprocess.CalledProcessError:
            try:
                with urlopen(f"https://raw.githubusercontent.com/{s.REPO}/{sha}/{key}", timeout=20) as response:
                    data = response.read()
            except HTTPError as e:
                if e.code != 404:
                    raise
                data = None
    blob = None if data is None else hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()
    return data or b"", blob


def _load(src, sha, d, codes, industry=False, prior_ids=None):
    tables, ids = {}, {}
    for name in (*PARTS, *(("stock_basic",) if industry else ())):
        key = s.rawkey(d, name)
        content, ids[key] = _vintage(src, sha, key, prior_ids or {})
        table = {}
        for row in s.records(content):
            c = row.get("ts_code")
            if c not in codes or (name != "stock_basic" and row.get("trade_date") != d):
                continue
            if name == "limit_list_d" and row.get("limit_type") != "U":
                continue
            # Conflicting or duplicate observations cannot establish a fact.
            table[c] = row if c not in table else {}
        tables[name] = table
    return tables, ids


def _profile(tables, code):
    q, cap, detail = (tables[k].get(code, {}) for k in PARTS)
    empty = dict.fromkeys(BANDS)
    if not s.p.valid_bar(q):
        return None, empty
    ref, _ = s.p.reference(q)
    hi, lo = s.p.pos(cap.get("up_limit")), s.p.pos(cap.get("down_limit"))
    if not (ref and hi and lo and s.p.normal_limits(ref, cap)
            and float(q["high"]) <= hi+s.p.CENT and float(q["low"]) >= lo-s.p.CENT):
        return None, empty
    if s.p.cents(q["close"]) != s.p.cents(hi):
        return False, empty

    data = dict(empty, gap=float(q["open"])/ref-1)
    if not detail or s.p.cents(detail.get("close")) != s.p.cents(hi):
        return True, data
    first, last = (s.p.clock(detail.get(k)) for k in ("first_time", "last_time"))
    if first is not None and (last is None or first <= last):
        data["first"] = first
    opens = s.p.num(detail.get("open_times"))
    if opens is not None and opens >= 0 and opens.is_integer():
        data["opens"] = int(opens)
    # Source limit-list amounts use yuan, daily.amount is in thousands of yuan.
    seal = s.p.num(detail.get("seal_amount"))
    if seal is None:
        seal = s.p.num(detail.get("fd_amount"))
    amount = s.p.pos(detail.get("amount")) or (s.p.pos(q.get("amount")) or 0) * 1000
    if seal is not None and seal > 0 and amount:
        data["seal"] = seal / amount
    return True, data


def _describe(data):
    gap, minute, opens, seal = (data.get(k) for k in BANDS)
    def clock(m):
        seconds = int(round((m+570)*60))
        return f"{seconds//3600:02d}:{seconds//60%60:02d}:{seconds%60:02d}"
    return "、".join([
        "开盘缺口" + (f"{gap:+.2%}" if gap is not None else "待核"),
        "首封" + (clock(minute) if minute is not None else "待核"),
        "炸板" + (str(opens)+"次" if opens is not None else "待核"),
        "封单/成交额" + (f"{seal:.2%}" if seal is not None else "待核"),
    ])


def _signature(day, source, due):
    t = day.get("T")
    t_blobs = {s.rawkey(t, k): source.index.get(s.rawkey(t, k)) for k in PARTS} if due else {}
    return [METHOD, day["D"], t, day["upstream_sha"], [r["code"] for r in day["rows"]], due, t_blobs]


def build_report(day, source, as_of, previous=None):
    d, t, sha = day["D"], day.get("T"), day["upstream_sha"]
    date8(d); date8(as_of)
    if t:
        date8(t)
    if (t and t <= d) or d > as_of or not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise ValueError("invalid path report dates or upstream revision")
    due = bool(t and t <= as_of)
    signature = _signature(day, source, due)
    if previous and previous.get("input_signature") == signature:
        return previous
    codes = {r["code"] for r in day["rows"]}
    if len(codes) != len(day["rows"]):
        raise ValueError("duplicate ticker in frozen list")
    same_vintage = (previous and previous.get("method") == METHOD and previous.get("D") == d
                    and previous.get("upstream_sha") == sha)
    prior_ids = previous.get("source_blobs", {}).get("D", {}) if same_vintage else {}
    day_tables, first_blobs = _load(source, sha, d, codes, industry=True, prior_ids=prior_ids) if codes else ({}, {})
    later, next_blobs = _load(source, source.head, t, codes) if due and codes else ({}, {})
    rows = []
    for candidate in day["rows"]:
        code = candidate["code"]
        raw_industry = (day_tables["stock_basic"].get(code, {}).get("industry") or "").strip()
        industry = raw_industry if raw_industry.lower() not in ("", "null", "nan", "none", "--") else None
        first_board, a = _profile(day_tables, code)
        label, up, down, known = "UNKNOWN", None, None, 0
        details = "D 首板：" + _describe(a)
        if first_board is True:
            if t and not due:
                label = "BASELINE"
            elif due:
                next_board, b = _profile(later, code)
                if next_board is False:
                    label = "BROKEN"
                    details += "。T 收盘未封二板"
                elif next_board is True:
                    label, up, down, known = classify(a, b)
                    details += "。T 二板：" + _describe(b)
                else:
                    details += "。T 收盘尚未核实"
        rows.append(dict(code=code, industry=industry, label=label, up=up, down=down, known=known, details=details))
    return dict(method=METHOD, D=d, T=t, as_of=as_of, upstream_sha=sha,
                observation_sha=source.head if due else None, input_signature=signature,
                source_blobs={"D":first_blobs, "T":next_blobs}, rows=rows)


def refresh_paths(days, source, as_of, out, save):
    for day in days:
        if day["status"] not in ("READY", "BACKTEST", "EMPTY") or day["D"] > as_of:
            continue
        path = Path(out) / "paths" / (day["D"] + ".json")
        previous = json.loads(path.read_bytes()) if path.exists() else None
        report = build_report(day, source, as_of, previous)
        if report is not previous:
            save(path, report)
