"""Frozen MX04-S inference on a single, complete D-day pool.

The caller validates the roster and the five prior sessions. The promotion
proxy here is internal to C and must never replace the official promotion rank.
"""
from datetime import datetime
import hashlib
from itertools import combinations, permutations
import json
import math
from pathlib import Path
import re

VERSION = "MX04-S"
NAME = "MX04-S 三席分工模型"
MANIFEST_SHA256 = "30abd64b290c7070c61a9dfaceeb467eec974fdf84e3b7ae679e8e1c9c4867e3"
ROOT = Path(__file__).resolve().parent / "artifacts" / "mx04s"
RAW = "d_gap turnover log_amount first last opens seal_ratio vol_ratio5 bias5 close low".split()
LEGS = ["wst", "wsn", "wsm"]
HEAD = "p_star star_gain extra_gain small_loss deep_loss p_cash p10 p15 p20 p_deep net".split()
SCALES = [.30, .05, .045, .04, .05, .25, .30, .22, .15, .32, .065]
RANKS = ["P", "r_SD01", "r_Q4", "r_HIT"]


def _check(condition, message):
    if not condition:
        raise ValueError("MX04-S " + message)


def _verified_bytes(path, digest):
    data = path.read_bytes()
    _check(hashlib.sha256(data).hexdigest() == digest, "digest mismatch " + path.name)
    return data


def _read():
    meta = json.loads(_verified_bytes(ROOT / "manifest.json", MANIFEST_SHA256))
    _check(meta["schema"] == "dc30.mx04s.v1" and meta["id"] == VERSION and meta["name"] == NAME
           and meta["training_last_possible_label"] < meta["frozen_cut"] == "20261001"
           and meta["daily_source"] == "njedu2023-prog/a-share-top3-data"
           and meta["round_trip_cost"] == .0045, "release mismatch")
    _verified_bytes(ROOT.parent / "sd01" / "manifest.json", meta["sd01_sha256"])
    files = {name: _verified_bytes(ROOT / name, sha) for name, sha in meta["files"].items()}
    return meta, files


def verify():
    meta, _ = _read()
    return dict(meta, sha256=MANIFEST_SHA256, artifact_path="cascade/artifacts/mx04s/manifest.json")


def _percentiles(frame):
    # Centered cross-sectional percentiles, with average ties and unavailable inputs neutral.
    return ((frame.rank(method="average") - 1).div((frame.count() - 1).replace(0, float("nan")))
            * 2 - 1).fillna(0)


def _base(rows, recent_codes, tree, q4):
    import numpy as np
    import pandas as pd
    from catboost import CatBoostRegressor

    data = []
    n = len(rows)
    for row in sorted(rows, key=lambda r: r["code"]):
        code, ctx, pred = row["code"], row["context"], row["prediction"]
        _check(re.fullmatch(r"(?:60[0-9]{4}\.SH|00[0-9]{4}\.SZ)", code), "invalid code")
        low, close = ctx["low"], ctx["close"]
        _check(0 < low <= close and math.isfinite(close), "invalid D prices")
        data.append(dict(code=code, repeat=code in recent_codes, close=close, low=low / close - 1,
                         wst=pred["sd01_t"], wsn=pred["sd01_night"], wsm=pred["sd01_morning"],
                         **{k: row["inputs"][k] for k in RAW[:-2]}))
    x = pd.DataFrame(data)
    _check(x.code.is_unique, "duplicate code")
    x[RAW] = x[RAW].astype(float)
    _check(not np.isinf(x[RAW].to_numpy()).any() and np.isfinite(x[LEGS].to_numpy(float)).all(),
           "invalid D factors")
    pct = _percentiles(x[RAW]).to_numpy(float)
    features = np.column_stack([x[RAW], pct, x.repeat.astype(float), np.full(n, n)]).astype("float32")
    cb = CatBoostRegressor().load_model(blob=tree)
    _check(cb.tree_count_ == 96 and len(cb.feature_names_) == features.shape[1]
           and not np.isinf(features).any(), "TOP3 inputs")
    x[HEAD] = cb.predict(features, thread_count=1) * SCALES
    _check(np.isfinite(x[HEAD]).all().all(), "invalid TOP3 output")
    x["r_HIT"] = x.p_star.rank(method="first", ascending=False).astype(int)

    # Frozen Q4 model. The innovation is the residual of a same-day projection.
    _check(q4["features"] == RAW, "Q4 feature order")
    design = np.column_stack([np.ones(n), pct])
    code = x.code.to_numpy()
    x["P"] = np.lexsort((code, -(design @ q4["promotion"]))).argsort() + 1
    x["sd"] = x[LEGS].to_numpy(float).sum(axis=1) - .0045
    order = np.lexsort((code, -np.round(x.sd.to_numpy(), 11)))
    x["r_SD01"] = order.argsort() + 1
    a = design[order]
    no, win, loss = [1 / (1 + np.exp(-np.clip(a @ q4[k], -30, 30))) for k in ("no", "win", "loss")]
    gap = a @ q4["gap"]
    z = np.column_stack([np.ones(n), x.wst.to_numpy()[order]])
    innovation = gap - z @ np.linalg.lstsq(z, gap, rcond=None)[0]
    value = .10 * win - .08 * loss
    adjust = np.where((x.P.to_numpy()[order] <= 10) & (np.arange(n) >= 10), value - value.mean(), 0.)
    sd = x.sd.to_numpy()[order]
    q = sd + ((sd - .25 * innovation) * (1 - no) - sd + adjust
              + q4["repeat_shift"] * x.repeat.to_numpy(float)[order])
    x["q_before_intercept"] = q[order.argsort()]
    x["r_Q4"] = np.argsort(-q, kind="stable").argsort()[order.argsort()] + 1
    return x


def _c_order(x, b):
    import numpy as np
    from scipy.special import expit

    n = len(x)
    x["votes"] = x[RANKS].le(6).sum(axis=1) / 4
    f = _percentiles(x[RAW + LEGS + HEAD]).add_prefix("pct_")
    f["size"] = np.tanh(np.log(n / 35))
    f["repeat"] = x.repeat.astype(float)
    for k in RANKS:
        f["high_" + k] = 1 - 2 * (x[k] - 1) / max(n - 1, 1)
        f["head_" + k] = 1 / np.sqrt(x[k])
    f["votes"] = x.votes
    f["disagree"] = f.high_r_HIT - f.high_r_SD01
    f["tail_direction"] = f.pct_p10 - f.pct_p_deep
    f["common_tail"] = f.pct_p10 * f.pct_p_deep
    f["executable"] = f.high_P * f.pct_p_cash
    f["risk_hit"] = f.high_r_HIT * f.pct_p_deep
    for k, scale in zip(LEGS + ["q_before_intercept", "net"], [.015, .01, .01, .02, .02], strict=True):
        f["level_" + k] = np.tanh(x[k] / scale)
    _check(list(f.columns) == b["features"] and np.isfinite(f).all().all(), "C inputs")
    z = np.column_stack([np.ones(n), f.to_numpy(float)])
    cash, tail, up = [expit(z @ b[k]) for k in ("cash", "tail", "up")]
    gain = np.maximum(.10, z @ b["gain"])
    loss = np.minimum(-.08, z @ b["loss"])
    mid = np.clip(z @ b["mid"], -.08, .10)
    c = (1 - cash) * (tail * (up * gain + (1 - up) * loss) + (1 - tail) * mid)
    x["cash"], x["tail"], x["up"], x["b"] = cash, tail, up, z @ b["b"]
    # Only nominated stocks receive C estimates. Outside their union SD01 is preserved.
    eligible = x.votes.to_numpy() > 0
    x["score"] = np.where(eligible, c, x.sd)
    _check(np.isfinite(x.score).all(), "invalid score")
    order = np.lexsort((x.code.to_numpy(), np.where(eligible, -c, x.r_SD01), ~eligible))
    x["r_C"] = order.argsort() + 1
    return order


def _roles(x, order, single):
    import numpy as np
    from scipy.special import softmax

    # At most 20 trios times 6 assignments. Ties follow lexicographic C-rank order.
    h = x.iloc[order[:6]]
    n = len(x)
    cash, tail, up, c, b = h[["cash", "tail", "up", "score", "b"]].to_numpy(float).T
    big, deep = (1 - cash) * tail * up, (1 - cash) * tail * (1 - up)
    # The role model uses a different rank-column order from the C transform.
    pct = 1 - 2 * (h[["P", "r_HIT", "r_SD01", "r_Q4"]].to_numpy() - 1) / (n - 1)
    z = np.c_[np.ones(len(h)), np.tanh(c / .02), np.tanh(b / .02), cash, tail, up, 2 * big, 2 * deep,
              (h.r_C.to_numpy() - 1) / 5, pct, h.votes.to_numpy(), np.full(len(h), np.tanh(np.log(n / 35)))]
    logits = z @ single
    win = softmax(np.c_[logits, np.zeros(len(h))], axis=1)[:, 0]
    groups = np.array(list(combinations(range(len(h)), 3)))
    roles = groups[:, np.array(list(permutations(range(3))))]
    bonus = .04 * ((win - deep)[roles[:, :, 0]] + (big - .5 * deep)[roles[:, :, 2]])
    best = bonus.argmax(axis=1)
    utility = c[groups].sum(axis=1) + bonus[np.arange(len(groups)), best]
    _check(np.isfinite(utility).all(), "invalid role objective")
    i = utility.argmax()
    picked = list(order[roles[i, best[i]]])
    return picked + [j for j in order if j not in picked]


def score(day, rows, recent_codes):
    """Return frozen full-pool ranks keyed by code. Scores exclude the role bonus."""
    meta, files = _read()
    _check(isinstance(day, str) and len(day) == 8 and day >= meta["frozen_cut"]
           and datetime.strptime(day, "%Y%m%d").strftime("%Y%m%d") == day, "invalid D")
    rows = list(rows)
    if not rows:
        return {}
    _check(recent_codes is not None, "missing five-session history")
    params = json.loads(files["weights.json"])
    x = _base(rows, set(recent_codes), files["top3.cbm"], params["q4"])
    order = _c_order(x, params["c"])
    if len(rows) >= 3:
        order = _roles(x, order, params["single"])
    result = {}
    for rank, index in enumerate(order, 1):
        r = x.iloc[index]
        role = meta["roles"][rank - 1] if len(rows) >= 3 and rank <= 3 else None
        result[r.code] = dict(profit_rank=rank, profit_score=float(r.score),
                              mx04s_role=role, mx04s_c_rank=int(r.r_C),
                              mx04s_score_source="MX02-C" if r.votes else "SD01",
                              sd01_profit_rank=int(r.r_SD01), sd01_profit_score=float(r.sd))
    return result
