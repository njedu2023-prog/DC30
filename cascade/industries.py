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


def _stock_basic(source, sha, d):
    key = s.rawkey(d, "stock_basic")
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
    if not isinstance(report, dict) or set(report) != {"D", "upstream_sha", "source_blob", "rows"}:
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
    raw = _stock_basic(source, sha, d) if codes else None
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
    for day in days:
        if day["status"] not in {"READY", "EMPTY", "BACKTEST"}:
            continue
        date8(day["D"])
        file = Path(out) / "industries" / (day["D"] + ".json")
        previous = json.loads(file.read_bytes()) if file.exists() else None
        updated = build_report(day, source, previous)
        if updated is not previous:
            save(file, updated)
