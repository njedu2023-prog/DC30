"""Explicit offline training, never invoked by the daily ranking job.

Rebuild the pinned reference bundle with the historical, source-only 13:01 panel.
Each Ridge example uses its own month's out-of-time HGB and Platt predictions.
"""
import argparse
from collections import Counter, defaultdict
import gzip
import hashlib
import json
import math
from pathlib import Path

import numpy as np
import sklearn
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression, Ridge
from threadpoolctl import threadpool_limits

from .model import FEATURES, RIDGE_FEATURES, SCHEMA, SOURCE, check, date, design, score

# These are the validated source-panel and full-pool eligibility receipts for v1.
# A future source vintage needs a separate review and model ID.
PANEL_SHA = "6cb4c4a2c90cd695e79e991f87bd7fec987bfbcc8d22f3f338e0e3486893e1d6"
AUDIT_SHA = "08ee3e0e306cdfe44d3eb0d523878bc9a0684a9719176107a9bd8b8ed50ff5da"
UPSTREAM = "4f2e677b933deda1ff67fe3229ca004b5172c9ed"
EFFECTIVE = "20261201"
HGB = dict(learning_rate=.07, max_iter=60, max_leaf_nodes=7, min_samples_leaf=30,
           l2_regularization=1., early_stopping=False, random_state=20261206)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def panel_rows(panel, audit):
    buf = audit.read_bytes()
    check(sha(buf) == AUDIT_SHA and sha(panel.read_bytes()) == PANEL_SHA, "unverified training data")
    a = json.loads(buf)
    m = a["input_manifest"]
    check(m["head"] == UPSTREAM and m["repository"] == SOURCE, "wrong upstream")
    days = {d: x["counts"].get("candidates", 0) for d, x in a["dates"].items()
            if x["pool_complete_under_snapshots"]}
    with gzip.open(panel, "rt", encoding="utf-8") as f:
        rows = sorted((r for r in map(json.loads, f) if r["date"] in days),
                      key=lambda x: (x["date"], x["ts_code"]))
    check(Counter(r["date"] for r in rows) == Counter(days), "incomplete daily universe")
    check(len({(r["date"],r["ts_code"]) for r in rows}) == len(rows), "duplicate stock-day")
    for r in rows:
        d, o = date(r["date"]), r["outcome"]
        check(o["planned_exit_clock"] == "13:01" and o["first_exit_bar_end"] == "13:02","wrong exit target")
        if r["promoted"] is not None:
            check(r["promoted"] in (0, 1) and d < r["promotion_known_date"] == o["T"],
                  "bad promotion label chronology")
        if o["slot_return"] is not None:
            check(math.isfinite(o["slot_return"]) and d < o["T"] <= o["known_date"], "bad payoff label")
            if o["filled"] is False:
                check(o["slot_return"] == 0 and o["known_date"] == o["T"], "bad no-fill label")
            else:
                check(o["filled"] is True and o["status"] == "CLOSED" and
                      o["T"] < o["U"] <= o["exit_date"] <= o["known_date"]
                      and (o["exit_date"] > o["U"] or o["exit_bar_end"] >= "13:02"),
                      "missing 13:01 exit evidence")
    return rows, m


def export_head(h, calibration, cols):
    trees = []
    for (predictor,) in h._predictors:
        tree = []
        for n in predictor.nodes:
            if n["is_leaf"]:
                tree.append([float(n["value"])])
            else:
                check(not n["is_categorical"], "only numeric HGB splits supported")
                cut = float(n["num_threshold"])
                # sklearn can isolate missing values using a +infinity threshold.
                check(math.isfinite(cut) or cut == math.inf, "unhandled histogram threshold")
                tree.append([cols[int(n["feature_idx"])], cut if math.isfinite(cut) else None,
                             bool(n["missing_go_to_left"]), int(n["left"]), int(n["right"])])
        trees.append(tree)
    return dict(baseline=float(h._baseline_prediction[0,0]), trees=trees,
                platt_slope=float(calibration.coef_[0,0]), platt_intercept=float(calibration.intercept_[0]))


def fold(X,D,K,y,cut):
    eligible=(D<cut)&(K<cut)&np.isfinite(y)
    days=sorted(set(D[eligible]))
    tail=max(5, math.ceil(len(days)*.25))
    start=days[-tail] if len(days)>tail else cut
    fit=eligible&(D<start)&(K<start)
    cal=eligible&(D>=start)
    if not (sum(fit)>=200 and len(set(D[fit]))>=12 and sum(cal)>=80 and len(set(D[cal]))>=5
            and sum(y[fit])>=15 and sum(y[cal])>=8 and len(set(y[fit]))==len(set(y[cal]))==2):
        return None
    cols=[j for j in range(X.shape[1]) if len(np.unique(X[fit,j][np.isfinite(X[fit,j])]))>=2]
    h=HistGradientBoostingClassifier(**HGB).fit(X[fit][:,cols],y[fit])
    platt=LogisticRegression(C=1.,solver="lbfgs",max_iter=1000).fit(
        h.decision_function(X[cal][:,cols])[:,None],y[cal])
    audit=dict(asof=cut,train_dates=len(set(D[fit])),calibration_dates=len(set(D[cal])),
               train_n=int(sum(fit)),calibration_n=int(sum(cal)),fit_max_label=str(max(K[fit])),
               calibration_first_signal=str(min(D[cal])),calibration_max_label=str(max(K[cal])))
    check(audit["fit_max_label"] < audit["calibration_first_signal"] and
          audit["calibration_max_label"]<cut, "time-overlapping calibration")
    return h,platt,cols,audit


def fit_bundle(rows, manifest):
    D=np.array([r["date"] for r in rows])
    K=np.array([r["promotion_known_date"] or "99999999" for r in rows])
    y=np.asarray([r["promoted"] for r in rows],dtype=float)
    raw=[[r["f"][k] for k in FEATURES] for r in rows]
    X=np.array(raw,dtype=float)
    days=defaultdict(list)
    for i,d in enumerate(D):days[str(d)].append(i)
    months=sorted({d[:6] for d in days if d[:6]<=EFFECTIVE[:6]})
    feats=[]; targets=[]; ds=[]; known=[]; closed=0; folds=[]; final=None
    for m in months:
        signals=sorted(d for d in days if d[:6]==m)
        cut=EFFECTIVE if m==EFFECTIVE[:6] else signals[0]
        result=fold(X,D,K,y,cut)
        if not result:
            continue
        h,platt,cols,audit=result
        folds.append(audit)
        if m==EFFECTIVE[:6]:
            final=(export_head(h,platt,cols),h,platt,cols)
            break
        for day in signals:
            inds=days[day]
            p=platt.predict_proba(h.decision_function(X[inds][:,cols])[:,None])[:,1]
            for idx,vector in zip(inds,design([raw[i] for i in inds],p)):
                o=rows[idx]["outcome"]
                if o["slot_return"] is None or o["known_date"]>=EFFECTIVE:
                    continue
                feats.append(vector); targets.append(o["slot_return"]); ds.append(day)
                known.append(o["known_date"]); closed+=o["filled"] is True
    check(final and closed>=40 and len(set(ds))>=15 and max(known)<EFFECTIVE,"insufficient mature data")
    hgb,h,platt,cols=final
    per_day=Counter(ds)
    w=np.array([1/per_day[d] for d in ds])
    w/=w.mean()
    mat=np.array(feats); mu=np.average(mat,axis=0,weights=w)
    sd=np.sqrt(np.average((mat-mu)**2,axis=0,weights=w)); sd[sd<1.e-8]=1.
    ridge=Ridge(alpha=10,solver="svd").fit((mat-mu)/sd,np.array(targets),sample_weight=w)
    out=dict(schema=SCHEMA,model_id="dc30-firstboard-hgb-platt-ridge-1301-v1-20261201",
             effective_from=EFFECTIVE,exit_clock="13:01",timezone="Asia/Shanghai",round_trip_cost=.0045,
             source=dict(repo=SOURCE,commit=UPSTREAM,manifest_sha256=manifest["sha256"],
                         panel_sha256=PANEL_SHA,pool_audit_sha256=AUDIT_SHA),
             training=dict(max_label_date=max(max(known),folds[-1]["calibration_max_label"]),
                           ridge_max_label=max(known),ridge_dates=len(set(ds)),ridge_labels=len(ds),
                           ridge_closed=closed,ridge_cash=len(ds)-closed,promotion_folds=folds,
                           sklearn_version=sklearn.__version__,numpy_version=np.__version__,
                           protocol="Monthly expanding, purged chronological calibration. No warm-up prior in Ridge.",
                           target="13:01 after-cost per scheduled slot; verified no-fill = 0; unknown excluded."),
             features=list(FEATURES),hgb=hgb,ridge=dict(alpha=10,solver="svd",features=RIDGE_FEATURES,
             means=mu.tolist(),scales=sd.tolist(),coefficients=ridge.coef_.tolist(),
             intercept=float(ridge.intercept_)))
    # Serving parity checked on *every* complete reference cross-section in the serving month.
    for day,ix in days.items():
        if day<EFFECTIVE:continue
        p=platt.predict_proba(h.decision_function(X[ix][:,cols])[:,None])[:,1]
        ref=ridge.predict((np.array(design([raw[i] for i in ix],p))-mu)/sd)
        got={r["code"]:r for r in score(out,[rows[i] for i in ix],day)}
        px=[got[rows[i]["ts_code"]]["promotion_probability"] for i in ix]
        rr=[got[rows[i]["ts_code"]]["profit_score"] for i in ix]
        np.testing.assert_allclose(p,px,rtol=0,atol=1e-12)
        np.testing.assert_allclose(ref,rr,rtol=0,atol=1e-12)
    return out


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("panel","audit","out"):
        parser.add_argument("--"+name,required=True,type=Path)
    a=parser.parse_args()
    with threadpool_limits(limits=1):
        model=fit_bundle(*panel_rows(a.panel,a.audit))
    payload=(json.dumps(model,ensure_ascii=False,sort_keys=True,allow_nan=False,separators=(",",":"))+"\n").encode()
    a.out.mkdir(parents=True,exist_ok=True)
    (a.out/"frozen-model.json").write_bytes(payload)
    (a.out/"frozen-model.sha256").write_text(sha(payload)+"\n")
    print(model["model_id"],sha(payload),model["training"]["ridge_labels"])


if __name__ == "__main__":
    main()
