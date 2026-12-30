"""Versioned D-day ranking with frozen HGB/Platt and profit models.

The caller establishes the integrity and completeness of D's stock universe.
This module deliberately cannot fetch prices, train or place orders.
"""
import hashlib
import json
import math
import re
from datetime import datetime
from pathlib import Path
from . import mx04s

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
    model["_artifact_sha256"] = expected_sha256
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


def _base_score(model, candidates, signal_date, *, conditional_head=None):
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
    head = model["ridge"] if conditional_head is None else conditional_head
    for i, row in enumerate(design(raw, pr)):
        terms = zip(row, head["means"], head["scales"], head["coefficients"], strict=True)
        # The two frozen scorers differ slightly in floating-point operation order.
        if conditional_head is None:
            val = head["intercept"] + sum(b * ((v-m) / sd) for v, m, sd, b in terms)
        else:
            val = head["intercept"] + sum(b * (v-m) / sd for v, m, sd, b in terms)
        check(math.isfinite(val) and math.isfinite(pr[i]), "non-finite score")
        rows[i].update(profit_score=val, promotion_probability=pr[i])
    for col, rank in (("promotion_probability", "promotion_rank"), ("profit_score", "profit_rank")):
        rows.sort(key=lambda r: (-r[col], r["code"]))
        for i, r in enumerate(rows, 1):
            r[rank] = i
    return rows


# Official release is selected by signal day, including during delayed catch-up.
R4_START = "20261207"
R4_SHA256 = "bb51ff7386182853794df7c4d137470d2fa6f38aa5307772655f727d4d589e30"
R4_INPUTS = ("opens", "first", "seal_ratio", "turnover", "amount_ratio5", "bias5", "bias20", "d_gap")


MX04S_ID = mx04s.VERSION
MX04S_START = "20261230"
MX04S_SHA256 = mx04s.MANIFEST_SHA256
SD01_START = "20261214"
SD01_ID = "SD01"
SD01_SHA256 = "5d6d932ebc02949a8b8e169c4f9f76db8c0d76ea5c9079a290017a5331a759b1"


ORIGINAL_057_START = "20261214"
ORIGINAL_057_ID = "+0.57/20261211"
ORIGINAL_057_SHA256 = "ecec47d4b54911164c4d34dc092f251b14cb742396330c2b59ad23a78a754419"


def original_057_release(model):
    body = (ROOT / "artifacts/original-057.json").read_bytes()
    check(hashlib.sha256(body).hexdigest() == ORIGINAL_057_SHA256, "original 057 artifact digest mismatch")
    release = json.loads(body)
    check(release["name"] == ORIGINAL_057_ID and release["schema"] == "dc30.local.conditional-net.v1"
          and release["source"]["repo"] == SOURCE and release["reference_sha256"] == model.get("_artifact_sha256")
          and release["hgb"] == model["hgb"] and release["raw_features"] == list(FEATURES)
          and release["ridge"]["features"] == RIDGE_FEATURES
          and release["clock"] == "13:01" and date(release["training_last_possible_label"]) < ORIGINAL_057_START,
          "original 057 reference model or features mismatch")
    return release


def rank4_release(model):
    body = (ROOT / "artifacts/rank4-residual-v2.json").read_bytes()
    check(hashlib.sha256(body).hexdigest() == R4_SHA256, "rank4 artifact digest mismatch")
    release = json.loads(body)
    fit = release["fit"]
    check(release["schema"] == "dc30.rank4-residual.v1" and release["effective_from"] == R4_START
          and release["base_version"] == model["model_id"]
          and release["base_sha256"] == model.get("_artifact_sha256"), "rank4 base/version mismatch")
    check(fit["features"] == [*R4_INPUTS, *["missing_"+f for f in R4_INPUTS]]
          and date(fit["learned_through"]) < R4_START and release["mix"] == .25, "rank4 contract mismatch")
    return release


def sd01_release():
    path = "cascade/artifacts/sd01/manifest.json"
    body = (ROOT.parent / path).read_bytes()
    check(hashlib.sha256(body).hexdigest() == SD01_SHA256, "SD01 manifest digest mismatch")
    meta = json.loads(body)
    check(meta["schema"] == "dc30.sd01.v1" and meta["id"] == SD01_ID
          and meta["effective_from"] == SD01_START and meta["daily_source"] == SOURCE
          and meta["feature_count"] == 413 and meta["clock"] == "10:19"
          and meta["round_trip_cost"] == .0045
          and date(meta["training_last_possible_label"]) < SD01_START
          and [leg["key"] for leg in meta["legs"]] == ["t", "night", "morning"],
          "SD01 contract mismatch")
    return dict(meta, sha256=SD01_SHA256, artifact_path=path)


def mx04s_release():
    meta = mx04s.verify()
    check(meta["sha256"] == MX04S_SHA256 and meta["sd01_sha256"] == SD01_SHA256
          and meta["daily_source"] == SOURCE and meta["effective_from"] == MX04S_START
          and meta["previous_sessions"] == 5 and meta["clock"] == "10:19"
          and meta["bar_end"] == "10:20" and date(meta["frozen_cut"]) <= MX04S_START,
          "MX04-S release contract mismatch")
    return meta


def version_for_day(model, signal_date):
    if date(signal_date) >= MX04S_START:
        return mx04s_release()["id"]
    if signal_date >= SD01_START:
        return sd01_release()["id"]
    return rank4_release(model)["version"] if signal_date >= R4_START else model["model_id"]


def _score_legacy(model, candidates, signal_date):
    candidates = list(candidates)
    rows = _base_score(model, candidates, signal_date)
    if signal_date < R4_START:
        return rows
    release = rank4_release(model)
    fit = release["fit"]
    inputs = {c["ts_code"]: c["f"] for c in candidates}
    raw = [[inputs[r["code"]][name] for name in R4_INPUTS] for r in rows]
    columns = [percentiles(col) for col in zip(*raw)]
    for i, r in enumerate(rows):
        vector = [*(2 * col[i] - 1 for col in columns), *(float(x is None) for x in raw[i])]
        residual = fit["intercept"] + sum(b * (x - m) / sd for x, m, sd, b in
                                           zip(vector, fit["mu"], fit["sd"], fit["coef"], strict=True))
        adj = release["mix"] * residual
        val = r["profit_score"] + adj
        check(math.isfinite(val), "non-finite rank4 score")
        r.update(base_profit_score=r["profit_score"], base_profit_rank=r["profit_rank"],
                 rank4_score_adjustment=adj, profit_score=val)
    rows.sort(key=lambda r: (-r["profit_score"], r["code"]))
    for i, r in enumerate(rows, 1):
        r["profit_rank"] = i
    if signal_date >= ORIGINAL_057_START:
        prior = {r["code"]: r for r in rows}
        rows = score_original_057(model, candidates, signal_date)
        for row in rows:
            old = prior[row["code"]]
            row.update(base_profit_score=old["base_profit_score"], base_profit_rank=old["base_profit_rank"],
                       rank4_profit_score=old["profit_score"], rank4_profit_rank=old["profit_rank"],
                       rank4_score_adjustment=old["rank4_score_adjustment"])
    return rows


def score_original_057(model, candidates, signal_date):
    """Run the original frozen scorer on D's full pool, independently of the official release calendar."""
    head = original_057_release(model)["ridge"]
    return _base_score(model, candidates, signal_date, conditional_head=head)


def archive_sd01_inputs(candidates, sd01_inputs):
    """Preserve the exact float32 vectors with the D snapshot, independent of future prices."""
    import base64
    import numpy as np
    for candidate in candidates:
        array = np.asarray(sd01_inputs[candidate['ts_code']], dtype='<f4')
        check(array.shape == (413,) and not np.isinf(array).any(), "invalid SD01 input")
        raw = array.tobytes()
        candidate['context']['sd01'] = dict(
            schema='dc30.sd01.features.v1', encoding='base64-little-endian-float32',
            sha256=hashlib.sha256(raw).hexdigest(), values=base64.b64encode(raw).decode('ascii'))


def _sd01_predictions(meta, codes, inputs):
    """Run the three original CatBoost artifacts. No fit, rescaling by day or model blending."""
    import numpy as np
    from catboost import CatBoostRegressor
    check(inputs is not None and len(codes) == len(inputs) and set(codes) == set(inputs),
          "SD01 requires matching full-pool D inputs")
    x = np.asarray([inputs[c] for c in codes], dtype='f4')
    check(x.shape == (len(codes), meta['feature_count']) and not np.isinf(x).any(),
          "invalid SD01 feature shape or values")
    available = np.isfinite(x[:, 315:364]).all(axis=1)
    check(np.all(available | (np.isnan(x[:, 315:364]).all(axis=1) & (x[:, 364:] == 0).all(axis=1))),
          "inconsistent SD01 minute indicators")
    parts = []
    for leg in meta['legs']:
        body = (ROOT / 'artifacts/sd01' / leg['file']).read_bytes()
        check(hashlib.sha256(body).hexdigest() == leg['sha256'], "SD01 weight digest mismatch")
        tree = CatBoostRegressor().load_model(blob=body)
        check(len(tree.feature_names_) == x.shape[1] and tree.tree_count_ == 95,
              "incompatible SD01 model")
        parts.append(tree.predict(x, thread_count=1)[:, 0] * leg['scale'])
    scores = np.column_stack(parts)
    check(np.isfinite(scores).all(), "non-finite SD01 score")
    net = scores.sum(axis=1) - meta['round_trip_cost']
    order = np.lexsort((codes, -np.round(net, 11))).argsort() + 1
    return {c: dict(sd01_t=float(t), sd01_night=float(n), sd01_morning=float(a),
                    sd01_minute_available=bool(ok), profit_score=float(y), profit_rank=int(r))
            for c, (t, n, a), y, r, ok in zip(codes, scores, net, order, available, strict=True)}


def score(model, candidates, signal_date, *, sd01_inputs=None, recent_codes=None):
    """Only the official scores nominate the ten paper accounts. Keep all comparison scores."""
    candidates = list(candidates)
    rows = _score_legacy(model, candidates, signal_date)
    if signal_date < SD01_START or not rows:
        return rows
    result = _sd01_predictions(sd01_release(), sorted(r['code'] for r in rows), sd01_inputs)
    for r in rows:
        r.update(original057_profit_score=r['profit_score'], original057_profit_rank=r['profit_rank'],
                 **result[r['code']])
    if signal_date >= MX04S_START:
        mx04s_release()
        by_code = {c['ts_code']: c for c in candidates}
        data = [dict(code=r['code'], name=r['name'], inputs=by_code[r['code']]['f'],
                     context=by_code[r['code']]['context'], prediction=r) for r in rows]
        ranked = mx04s.score(signal_date, data, recent_codes)
        check(ranked.keys() == by_code.keys(), "MX04-S incomplete ranking")
        for row in rows:
            update = ranked[row['code']]
            check(row['profit_rank'] == update['sd01_profit_rank']
                  and abs(row['profit_score'] - update['sd01_profit_score']) < 1e-12,
                  'MX04-S SD01 comparison mismatch')
            row.update(update)
    return sorted(rows, key=lambda r: r['profit_rank'])
