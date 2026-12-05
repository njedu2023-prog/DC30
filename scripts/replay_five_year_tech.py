"""Replay the two pre-ranked DC30 seats for the requested D window; preserve unknown returns."""
import argparse
from collections import Counter, defaultdict
import gzip
import hashlib
import json
from pathlib import Path
from statistics import mean

RANK = "tech_10_rank"
START = "20211206"
END = "20261204"


def records(path):
    with gzip.open(path, "rt", encoding="utf-8") as stream:
        for line in stream:
            yield json.loads(line)


def average(values):
    values = [v for v in values if v is not None]
    return mean(values) if values else None


def auxiliary_open_scenario(days):
    """Two independent cash books alternate entries; each book is free before its next turn."""
    runs = []
    run = []
    for d in days:
        complete = d["auxiliary_open_net"] is not None and d["T"] and d["U"]
        adjacent = run and run[-1]["T"] == d["D"] and run[-1]["U"] == d["T"]
        if not complete or not adjacent:
            if run:
                runs.append(run)
            run = []
        if complete:
            run.append(d)
    if run:
        runs.append(run)
    if not runs:
        return None
    longest = max(runs, key=len)
    books = [0.5, 0.5]
    peak = 1.0
    max_drawdown = 0.0
    path = []
    for i, d in enumerate(longest):
        books[i % 2] *= 1 + d["auxiliary_open_net"]
        nav = sum(books)
        peak = max(peak, nav)
        max_drawdown = max(max_drawdown, 1 - nav / peak)
        path.append(dict(settlement=d["U"], nav=nav))
    return dict(D_first=longest[0]["D"], D_last=longest[-1]["D"], first_entry=longest[0]["T"],
                batches=len(longest), initial_nav=1.0, final_nav=nav, max_drawdown=max_drawdown, path=path)


def replay(panel_path, ranks_path, audit, reference):
    panel_hash = hashlib.sha256(panel_path.read_bytes()).hexdigest()
    if panel_hash != audit["sha256"] or panel_hash != reference["panel_sha256"]:
        raise ValueError("panel identity mismatch")
    panel = {(r["date"], r["ts_code"]): r for r in records(panel_path)}
    groups = defaultdict(list)
    for rank in records(ranks_path):
        if START <= rank["date"] <= END:
            groups[rank["date"]].append(rank)
    days, tickets = [], []
    for date, all_ranks in sorted(groups.items()):
        cohort = sorted(all_ranks, key=lambda r: r[RANK])
        meta = audit["dates"][date]
        if not meta["pool_complete_under_snapshots"] or len(cohort) != meta["counts"]["candidates"]:
            raise ValueError("incomplete pool on " + date)
        if [r[RANK] for r in cohort] != list(range(1, len(cohort) + 1)) or len({r["ts_code"] for r in cohort}) != len(cohort):
            raise ValueError("invalid ranking on " + date)
        seats = []
        for rank in cohort[:2]:
            r = panel[date, rank["ts_code"]]
            o = r["outcome"]
            seat = dict(D=date, rank=rank[RANK], code=r["ts_code"], name=r["name"],
                        T=o["T"], U=o["U"], buy_proxy=o["filled"], entry=o["entry_price"],
                        exit_time=o["exit_time"], exit=o["exit_price"], reason=o["status"],
                        target_10_net=o["slot_return"], auxiliary_open_net=0.0 if o["filled"] is False else r["aux_net"])
            seats.append(seat)
            tickets.append(seat)
        day = dict(D=date, T=seats[0]["T"], U=seats[0]["U"], pool=len(cohort), seats=len(seats))
        for field in ["target_10_net", "auxiliary_open_net"]:
            vals = [s[field] for s in seats]
            day[field] = mean(vals) if all(v is not None for v in vals) else None
        days.append(day)
    return dict(D_window=[START, END], model=RANK, input_panel_sha256=panel_hash,
                rank_archive_sha256=hashlib.sha256(ranks_path.read_bytes()).hexdigest(),
                archive_dates=audit["date_count"], archive_first=audit["first_date"], archive_last=audit["last_date"],
                first_scored=days[0]["D"], last_scored=days[-1]["D"], scored_dates=len(days),
                confirmed_closed=sum(s["reason"]=="CLOSED" for s in tickets),
                known_nonfill=sum(s["buy_proxy"] is False for s in tickets),
                target_reason_counts=dict(Counter(s["reason"] for s in tickets)),
                primary_complete_days=sum(d["target_10_net"] is not None for d in days),
                auxiliary_complete_days=sum(d["auxiliary_open_net"] is not None for d in days),
                auxiliary_mean_on_complete_days=average(d["auxiliary_open_net"] for d in days),
                five_year_nav=None, five_year_max_drawdown=None, auxiliary_contiguous_open_scenario=auxiliary_open_scenario(days),
                coverage_note="The requested period has unarchived dates and unpriced exits. A self-financing NAV cannot be recovered.",
                dates=days,tickets=tickets)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ["panel", "ranks", "audit", "reference", "out"]:
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    read = lambda path: json.loads(path.read_text(encoding="utf8"))
    result = replay(args.panel, args.ranks, read(args.audit), read(args.reference))
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf8")


if __name__ == "__main__":
    main()
