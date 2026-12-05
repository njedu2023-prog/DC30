"""Offline-only five-year walk-forward, using the existing DC30 scoring function."""
import argparse
import collections
import gzip
import hashlib
import json
import math
import statistics
from pathlib import Path

from threadpoolctl import threadpool_limits
try:
    from . import compare_source_rankers as model
except ImportError:
    import compare_source_rankers as model

TECH = "tech_10"
BASE = "base_10"
REPORT_RANKS = range(1, 11)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_rows(path):
    result = {}
    with gzip.open(path, "rt", encoding="utf8") as stream:
        for line in stream:
            row = json.loads(line)
            key = row["date"], row["ts_code"]
            if key in result:
                raise ValueError(f"Duplicate candidate {key}")
            result[key] = row
    return result


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf8")


def write_lines(path, records, compressed=False):
    with path.open("wb") as raw:
        if compressed:
            with gzip.GzipFile(fileobj=raw, mode="wb", filename="", mtime=0) as stream:
                for row in records:
                    stream.write((json.dumps(row, ensure_ascii=False, separators=(",", ":"), allow_nan=False)+"\n").encode())
        else:
            for row in records:
                raw.write((json.dumps(row, ensure_ascii=False, separators=(",", ":"), allow_nan=False)+"\n").encode())


def avg(values):
    return statistics.fmean(values) if values else None


def seat(row, rank, eventual):
    out = row["outcome"]
    ret = out["slot_return"]; exit_date = out.get("exit_date"); price=out.get("exit_price")
    reason = out["status"]; tm=out.get("exit_time")
    if eventual and out["filled"] is True and row.get("eventual_slot_return") is not None:
        ret=row["eventual_slot_return"];exit_date=row["eventual_exit_date"]
        if exit_date!=out["U"]:
            reason="AFTER_U_VERIFIED"
        price=row.get("eventual_exit_price");tm=row.get("eventual_exit_time")
    return dict(code=row["ts_code"],name=row["name"],rank=rank,filled=out["filled"],entry_price=out.get("entry_price"),
                slot_return=ret,exit_date=exit_date,exit_price=price,exit_time=tm,reason=reason)


def summary(seats):
    known = [s["slot_return"] for s in seats if s["slot_return"] is not None]
    closed = [s["slot_return"] for s in seats if s["filled"] is True and s["slot_return"] is not None]
    return dict(seats=len(seats),closed=len(closed),nonfills=sum(s["filled"] is False for s in seats),
                unknown=len(seats)-len(known),winning_trades=sum(x>0 for x in closed),closed_win_rate=avg([x>0 for x in closed]),
                closed_mean=avg(closed),mean_known_seat=avg(known),worst_trade=min(closed,default=None))


def batch(records):
    amounts=[s["slot_return"] for s in records]
    return avg(amounts) if amounts and None not in amounts else None


def compare(ranked, panel):
    per_rank=collections.defaultdict(list); realized_by_rank=collections.defaultdict(list); full_rankings=[]
    schedule=[]; eventual_schedule=[]; daily=[]
    for d, scores in sorted(ranked.items()):
        tech=sorted(scores,key=lambda s:s["tech_10_rank"]);base=sorted(scores,key=lambda s:s["base_10_rank"])
        if sorted(s["tech_10_rank"] for s in tech)!=list(range(1,len(tech)+1)):
            raise ValueError("rank gap "+d)
        def seats(scored,arm,eventual):
            return [seat(panel[d,q["ts_code"]],q[arm+"_rank"],eventual) for q in scored]
        all_tech=seats(tech,TECH,False);both=all_tech[:2]; all_e=seats(tech,TECH,True)
        for s in all_e[:10]:
            realized_by_rank[s["rank"]].append(s)
        for s in all_tech[:10]:
            per_rank[s["rank"]].append(s)
        o=panel[d,tech[0]["ts_code"]]["outcome"]
        entry=dict(D=d,T=o["T"],U=o["U"],pool_size=len(tech))
        schedule.append(dict(**entry,seats=both))
        eventual_schedule.append(dict(**entry,seats=all_e[:2]))
        bas=seats(base[:2],BASE,False)
        daily.append(dict(D=d,tech=batch(both),base=batch(bas),pool=batch(all_tech),actual_exit=batch(all_e[:2]),
                          actual_pool=batch(all_e),actual_base=batch(seats(base[:2],BASE,True))))
        full_rankings.append(dict(D=d,profit=[q["ts_code"] for q in tech],
                                  promotion=[q["ts_code"] for q in sorted(scores,key=lambda q:q["promotion_score_rank"])]))
    return schedule,eventual_schedule,full_rankings,daily,per_rank,realized_by_rank


def matched_days(daily,peer,arm="tech"):
    paired=[(d[arm],d[peer]) for d in daily if d[arm] is not None and d[peer] is not None]
    return dict(days=len(paired),tech=avg([a for a,b in paired]),peer=avg([b for a,b in paired]),
                mean_difference=avg([a-b for a,b in paired]),wins=sum(a>b+1e-12 for a,b in paired))


def complete_training_view(rows):
    # Full D cross sections are unchanged, including in the training-period design matrix.
    # Hide immature/absent-feature rows' labels from the experiment; score and evaluate
    # the entire roster against untouched outcomes. Do not mutate original nested objects.
    view=[]
    for r in rows:
        if all(r['f'].get(k) is not None and math.isfinite(r['f'][k]) for k in model.FEATURES):
            view.append(r)
        else:
            view.append({**r,'promoted':None,'aux_net':None,'outcome':{**r['outcome'],'filled':None,'slot_return':None,'status':'EXCLUDED_FROM_FIT'}})
    return view


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ["features","outcomes","out"]:
        p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--train-complete-only",action="store_true",help="Fit only on 20/20 observed rows, continue scoring and evaluating every candidate")
    a=p.parse_args();a.out.mkdir(exist_ok=True,parents=True)
    F=load_rows(a.features);O=load_rows(a.outcomes)
    if set(F)!=set(O):
        raise ValueError(f"candidate sets differ {len(set(F)-set(O))} / {len(set(O)-set(F))}")
    rows=[{**F[k],**O[k]} for k in sorted(F)]
    for r in rows:
        if set(model.FEATURES)-r["f"].keys():raise ValueError("missing column")
    with threadpool_limits(limits=1):
        ranks,folds=model.scoring(complete_training_view(rows) if a.train_complete_only else rows)
    schedule,eventual,ranks_full,daily,per_rank,realized_by_rank=compare(ranks,{(r["date"],r["ts_code"]):r for r in rows})
    write_lines(a.out/"schedule.jsonl",schedule)
    write_lines(a.out/"schedule-actual-exit.jsonl",eventual)
    write_lines(a.out/"full-rankings.jsonl.gz",ranks_full,True)
    write_lines(a.out/"trades.jsonl.gz",schedule,True)
    write_lines(a.out/"trades-actual-exit.jsonl.gz",eventual,True)
    dump(a.out/"monthly-weights.json",folds)
    all_days=sorted({r["date"] for r in rows});scored=sorted(ranks)
    result=dict(requested_window=[all_days[0],all_days[-1]],input_dates=len(all_days),input_rows=len(rows),
                scored_window=[scored[0],scored[-1]],scored_dates=len(scored),scored_candidates=sum(map(len,ranks.values())),
                warmup_dates=[d for d in all_days if d not in ranks],features_sha256=sha(a.features),outcomes_sha256=sha(a.outcomes),
                rank_file_sha256=sha(a.out/"full-rankings.jsonl.gz"),model_columns=model.FEATURES,round_trip_cost=.0045,
                strict_top2=summary([s for d in schedule for s in d["seats"]]),realized_top2=summary([s for d in eventual for s in d["seats"]]),
                strict_by_rank={str(k):summary(per_rank[k]) for k in REPORT_RANKS}, versus_same_day_base=matched_days(daily,"base"),
                versus_same_day_all=matched_days(daily,"pool"),delayed_seats=sum(s.get("reason")=="AFTER_U_VERIFIED" for d in eventual for s in d["seats"]),
                realized_by_rank={str(k):summary(realized_by_rank[k]) for k in REPORT_RANKS},
                eventual_versus_pool=matched_days(daily,"actual_pool","actual_exit"),eventual_versus_base=matched_days(daily,"actual_base","actual_exit"),
                year_of_signal={})
    for year in sorted({d["D"][:4] for d in schedule}):
        take=[d for d in daily if d["D"][:4]==year]
        result["year_of_signal"][year]=dict(signal_days=len(take),strict=summary([s for d in schedule if d["D"].startswith(year) for s in d["seats"]]),
                                              versus_same_day_all=matched_days(take,"pool"),eventual_versus_pool=matched_days(take,"actual_pool","actual_exit"))
    if a.train_complete_only:result["training_subset"]="20/20 known, all candidates scored and evaluated"
    dump(a.out/"backtest.json",result)
    print(scored[0],scored[-1],len(scored),result["strict_top2"],flush=True)


if __name__=="__main__":
    main()
