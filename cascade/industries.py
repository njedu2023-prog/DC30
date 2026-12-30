"""D-date industry labels for the frozen stock list, from its upstream revision."""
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
from .industry_heat import observation, prior_point


def _read_at(source, sha, key):
    if sha == source.head:
        return source.read(key) if key in source.index else None
    try:
        return s.git(source.path, "show", sha + ":" + key)
    except subprocess.CalledProcessError:
        # A shallow checkout can lack this revision. Retain the frozen reference.
        try:
            with urlopen(f"https://raw.githubusercontent.com/{s.REPO}/{sha}/{key}", timeout=20) as response:
                return response.read()
        except HTTPError as e:
            if e.code != 404:
                raise
            return None


def _matches(report, d, sha, codes):
    if not isinstance(report, dict) or set(report) - {"heat"} != {"D", "upstream_sha", "source_blob", "rows"}:
        return False
    if report["D"] != d or report["upstream_sha"] != sha:
        return False
    rows = report["rows"]
    if not isinstance(rows, list) or len(rows) != len(codes):
        return False
    if not all(isinstance(r, dict) and set(r) == {"code", "industry"} and r["code"] == code
               and (r["industry"] is None or isinstance(r["industry"], str))
               for r, code in zip(rows, codes)):
        return False
    blob = report["source_blob"]
    return ((blob is None and all(r["industry"] is None for r in rows)) or
            (isinstance(blob, str) and bool(re.fullmatch("[0-9a-f]{40}", blob))))


def build_report(day, source, previous=None):
    d, sha = day["D"], day["upstream_sha"]
    date8(d)
    if not re.fullmatch("[0-9a-f]{40}", sha):
        raise ValueError("invalid upstream revision")
    codes = [r["code"] for r in day["rows"]]
    wanted = set(codes)
    if len(wanted) != len(codes):
        raise ValueError("duplicate stock in frozen list")
    if _matches(previous, d, sha, codes):
        return previous
    raw = _read_at(source, sha, s.rawkey(d, "stock_basic")) if codes else None
    blob = None
    found = {}
    if raw is not None:
        blob = hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()
        for r in s.records(raw):
            code = r.get("ts_code")
            if code not in wanted:
                continue
            text = (r.get("industry") or "").strip()
            found[code] = text if code not in found and text.lower() not in {"", "none", "nan", "null", "--"} else None
    return dict(D=d, upstream_sha=sha, source_blob=blob,
                rows=[dict(code=c, industry=found.get(c)) for c in codes])


def refresh_industries(days, source, out, save):
    if not days:
        return
    days = sorted(days, key=lambda day: day["D"])
    # daily.build includes pending sessions. Do not skip them to manufacture
    # five observations. Warm up the first chart from its own source revision.
    start = days[0]["D"]
    before = sorted({k.split("/")[3] for k in source.index
                     if re.fullmatch(r"data/raw/[0-9]{4}/[0-9]{8}/daily.csv", k)
                     and k.split("/")[3] < start})[-4:]
    recent = list(before)
    snapshots = {}
    for day in days:
        d = day["D"]
        date8(d)
        prior = recent[-4:]
        recent.append(d)
        if day["status"] not in {"READY", "EMPTY", "BACKTEST"}:
            continue
        file = Path(out) / "industries" / (d + ".json")
        previous = json.loads(file.read_bytes()) if file.exists() else None
        report = build_report(day, source, previous)
        heat = report["heat"] if "heat" in report else observation(day, _read_at, source)
        snapshots[d] = heat
        if heat:
            if "prior" not in heat:
                for old in prior:
                    if old in before and old not in snapshots:
                        seed = dict(D=old, upstream_sha=days[0]["upstream_sha"], rows=[])
                        snapshots[old] = observation(seed, _read_at, source)
            names = {r["name"] for r in heat["sectors"]}
            # Retain warm-up points when the checkout no longer includes those sessions.
            warm = [r for r in heat.get("prior", []) if r["D"] < start]
            points = warm or [prior_point(old, snapshots.get(old), names) for old in prior if old < start]
            points.extend(prior_point(old, snapshots.get(old), names) for old in prior if old >= start)
            heat = dict(heat, prior=points[-4:])
        updated = dict(report, heat=heat)
        if updated != previous:
            save(file, updated)
