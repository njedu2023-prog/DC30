"""Attributed, after-cost T+1 return for every ranked stock, independent of account cash paths."""
import hashlib
import json
from datetime import datetime, timedelta
from pathlib import Path

from .ledger import CAP, COST, date8
from src.dc30.exit_policy import EFFECTIVE_DATE, SUPPORTED_CLOCKS, policy_for_exit_date

SCHEMA = "dc30.cascade.exit-at-maturity.v1"


def scheduled_clock(day, u):
    """Frozen replay experiments keep their explicit target. Live execution follows U."""
    official = day.get("forward") or day.get("status") in ("READY", "EMPTY")
    if u and (not day.get("exit_clock") or (official and u >= EFFECTIVE_DATE)):
        return policy_for_exit_date(u)
    return day.get("exit_clock")


def _contract(day, quotes):
    d = day["D"]
    date8(d)
    t, u = quotes.schedule(d)
    # A frozen, known date must agree with independently verified trading sessions.
    conflict = any(day.get(k) and v and day[k] != v for k, v in (("T", t), ("U", u)))
    # Historical counterfactuals explicitly declare their clock; never substitute
    # a 10:00 historical observation for a snapshot marked 13:01 or vice versa.
    clock = scheduled_clock(day, u)
    return t, u, clock, conflict


def _fingerprint(day, quotes, as_of, schedule):
    """Only revisit a day when its roster, applicable policy, clock stage or evidence changes."""
    t, u, clock, conflict = schedule
    codes = [r["code"] for r in day["rows"]]
    blobs = {}
    if hasattr(quotes, "evidence"):
        for c in codes:
            if t and t <= as_of:
                blobs.update(quotes.evidence(t, c, False))
            if u and u <= as_of:
                blobs.update(quotes.evidence(u, c, True))
    signature = [SCHEMA, str(COST), str(CAP), day["D"], day.get("T"), day.get("U"),
                 day["status"], codes, t, u, clock, conflict, bool(t and t <= as_of),
                 bool(u and u <= as_of), blobs]
    return hashlib.sha256(json.dumps(signature, sort_keys=True).encode()).hexdigest()


def _row(c, t, u, clock, conflict, quotes, as_of):
    row = dict(code=c, net_return=None)
    def state(key, reason):
        return dict(row, status=key, reason=reason)
    if conflict or not t or not u:
        return state("CALENDAR_PENDING", "FROZEN_CALENDAR_CONFLICT" if conflict else "CALENDAR_UNVERIFIED")
    if clock not in SUPPORTED_CLOCKS:
        return state("EXIT_UNKNOWN", "UNVERIFIED_EXIT_CLOCK")
    if t > as_of:
        return state("PENDING", "AWAITING_ENTRY_DAY")
    buy = quotes.entry(t, c)
    if buy["state"] == "NO_FILL":
        return state("NO_FILL", buy["reason"])
    if buy["state"] == "UNKNOWN":
        return state("ENTRY_UNKNOWN", buy["reason"])
    if buy["state"] != "FILLED":
        raise ValueError("unexpected entry state")
    if buy["upper"] * (1 + COST) * 100 > CAP:
        return state("NO_FILL", "NO_LOT")
    row["buy_price"] = float(buy["price"])
    if u > as_of:
        return state("PENDING", "AWAITING_EXIT_DAY")
    # Look only inside U. A price on a later session is not a maturity-day return.
    sell = quotes.exit(u, c, clock)
    if sell["state"] == "UNKNOWN":
        return state("EXIT_UNKNOWN", sell["reason"])
    if sell["state"] == "BLOCKED":
        return state("DEFERRED", sell["reason"])
    if sell["state"] != "SOLD":
        raise ValueError("unexpected exit state")
    factor = buy["close"] / sell["reference"]  # Same corporate-action handling as the ledger.
    row["net_return"] = float(sell["price"] * factor / buy["price"] - 1 - COST)
    end = sell["bar_end"]
    start = end if end == "15:00:00" else (datetime.strptime(end, "%H:%M:%S") -
                                           timedelta(minutes=1)).strftime("%H:%M:%S")
    row.update(sell_date=u, sell_time=start, bar_end=end, sell_price=float(sell["price"]),
               reference_multiplier=float(factor))
    return state("SETTLED", sell["reason"])


def build_exit_report(day, quotes, as_of, *, upstream_sha, archive_sha):
    """Values are per invested principal, using an independent standard ticket for each stock."""
    date8(as_of)
    schedule = _contract(day, quotes)
    return _make(day, quotes, as_of, upstream_sha, archive_sha, schedule,
                 _fingerprint(day, quotes, as_of, schedule))


def _make(day, quotes, as_of, upstream_sha, archive_sha, schedule, fingerprint):
    t, u, clock, conflict = schedule
    return dict(schema=SCHEMA, D=day["D"], T=t, U=u, exit_clock=clock,
                as_of=as_of, ranking_status=day["status"], round_trip_cost=float(COST),
                scope="FULL_POOL_PER_STOCK_PROXY", simulation_only=True,
                upstream_repository="njedu2023-prog/a-share-top3-data",
                upstream_sha=upstream_sha, archive_sha=archive_sha, input_fingerprint=fingerprint,
                rows=[_row(r["code"], t, u, clock, conflict, quotes, as_of) for r in day["rows"]])


def refresh_exit_reports(days, quotes, as_of, out, *, upstream_sha, archive_sha, save):
    date8(as_of)
    for day in days:
        if day["status"] not in ("READY", "BACKTEST", "EMPTY"):
            continue
        target = Path(out) / "exits" / (day["D"] + ".json")
        schedule = _contract(day, quotes)
        fingerprint = _fingerprint(day, quotes, as_of, schedule)
        if target.exists() and hasattr(quotes, "evidence"):
            old = json.loads(target.read_bytes())
            if old.get("schema") == SCHEMA and old.get("input_fingerprint") == fingerprint:
                continue
        save(target, _make(day, quotes, as_of, upstream_sha, archive_sha, schedule, fingerprint))
