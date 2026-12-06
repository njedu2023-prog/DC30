"""Deterministic, dependency-free evaluation of a pinned HGB/Platt -> Ridge bundle.

The caller establishes the integrity and completeness of D's stock universe.
This module deliberately cannot fetch prices, train or place orders.
"""
import hashlib
import json
import math
import re
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SOURCE = "njedu2023-prog/a-share-top3-data"
FEATURES = tuple(("d_gap opens first last seal_ratio turnover log_amount vol_ratio5 vol_ratio20 "
                  "amount_ratio5 amount_ratio20 bias5 bias10 bias20 bias30 bias60 macd_dif_pct "
                  "macd_dea_pct macd_hist_pct kdj_j").split())
RIDGE_FEATURES = [*FEATURES, *["missing_" + f for f in FEATURES], "log_pool_size",
                  "promotion_probability", "promotion_probability_percentile"]
SCHEMA = "dc30.hgb_platt_ridge.1"
CODE = re.compile(r"(?:60\d{4}\.SH|00\d{4}\.SZ)\Z", re.ASCII)


def check(condition, message):
    if not condition:
        raise ValueError(message)


def date(value):
    check(isinstance(value, str) and re.fullmatch(r"[0-9]{8}", value), "expected YYYYMMDD")
    check(datetime.strptime(value, "%Y%m%d").strftime("%Y%m%d") == value, "invalid calendar date")
    return value


def load_model(path=None, *, expected_sha256=None):
    """Custom artifacts require a digest supplied by the caller, never by the artifact."""
    if path is None:
        path = ROOT / "artifacts" / "frozen-model.json"
        expected_sha256 = (ROOT / "artifacts" / "frozen-model.sha256").read_text().strip()
    check(isinstance(expected_sha256, str) and re.fullmatch(r"[a-f0-9]{64}", expected_sha256),
          "expected trusted model digest")
    body = Path(path).read_bytes()
    check(hashlib.sha256(body).hexdigest() == expected_sha256, "model digest mismatch")
    model = json.loads(body)
    check(model["schema"] == SCHEMA and model["source"]["repo"] == SOURCE and model["exit_clock"] == "13:01"
          and model["features"] == list(FEATURES) and model["ridge"]["features"] == RIDGE_FEATURES,
          "incompatible scoring contract")
    date(model["effective_from"])
    check(model["training"]["max_label_date"] < model["effective_from"], "future training data")
    return model


def probabilities(v):
    # Equivalent to sklearn's HGB decision function followed by its frozen Platt fit.
    if v >= 0:
        return 1.0 / (1.0 + math.exp(-v))
    x = math.exp(v)
    return x / (1.0 + x)


def hgb_probability(hgb, raw):
    s = hgb["baseline"]
    for tree in hgb["trees"]:
        i = 0
        while len(tree[i]) != 1:
            f, cut, nan_left, l, r = tree[i]
            x = raw[f]
            i = l if (nan_left if x is None else (cut is None or x <= cut)) else r
        s += tree[i][0]
    return probabilities(hgb["platt_slope"] * s + hgb["platt_intercept"])


def percentiles(values, default=0.5):
    """Midranks on observed values. Missing values receive the neutral percentile."""
    pairs = sorted((v, i) for i, v in enumerate(values) if v is not None)
    out = [default] * len(values)
    n = len(pairs)
    i = 0
    while i < n and n > 1:
        j = i + 1
        while j < n and pairs[i][0] == pairs[j][0]:
            j += 1
        pct = (i + j - 1) / (2 * (n - 1))
        for _, ix in pairs[i:j]:
            out[ix] = pct
        i = j
    return out


def design(raw, pr):
    n = len(raw)
    if not n:
        return []
    cols = [percentiles(col) for col in zip(*raw)]
    rp = percentiles(pr)
    return [[*(2.0 * col[i] - 1.0 for col in cols), *(float(v is None) for v in row),
             math.log1p(n), pr[i], rp[i]] for i, row in enumerate(raw)]


def score(model, candidates, signal_date):
    check(date(signal_date) >= model["effective_from"], "model wasn't fitted for this date")
    keys, rows, raw = set(), [], []
    for r in candidates:
        c = r["ts_code"]
        check(r["date"] == signal_date and isinstance(c, str) and CODE.fullmatch(c) and c not in keys,
              "stock/date/duplicate error")
        keys.add(c)
        check(isinstance(r["f"], dict) and set(FEATURES) <= r["f"].keys(), "missing feature column")
        v = [r["f"][f] for f in FEATURES]
        check(all(x is None or (type(x) in (int, float) and math.isfinite(x)) for x in v),
              "non-finite or non-numeric feature")
        raw.append(v)
        rows.append(dict(code=c, name=r["name"]))
    pr = [hgb_probability(model["hgb"], r) for r in raw]
    head = model["ridge"]
    for i, row in enumerate(design(raw, pr)):
        val = head["intercept"] + sum(b * ((v-m) / sd) for v, m, sd, b in
                                      zip(row, head["means"], head["scales"], head["coefficients"], strict=True))
        check(math.isfinite(val) and math.isfinite(pr[i]), "non-finite score")
        rows[i].update(profit_score=val, promotion_probability=pr[i])
    for col, rank in (("promotion_probability", "promotion_rank"), ("profit_score", "profit_rank")):
        rows.sort(key=lambda r: (-r[col], r["code"]))
        for i, r in enumerate(rows, 1):
            r[rank] = i
    return rows
