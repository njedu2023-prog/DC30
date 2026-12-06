"""Ten isolated deterministic paper accounts. All numbers returned by this module are JSON-safe."""
from __future__ import annotations

import re
from datetime import datetime,timedelta,time
from decimal import Decimal as Dec
from zoneinfo import ZoneInfo
from src.dc30.exit_policy import policy_for_exit_date

CAP=Dec("100000")
COST=Dec("0.0045")
CN=ZoneInfo("Asia/Shanghai")
CODE=re.compile(r"(?:60\d{4}\.SH|00\d{4}\.SZ)\Z",re.ASCII)
def date8(s):
    if not isinstance(s,str) or not re.fullmatch(r"[0-9]{8}",s):raise ValueError("invalid exchange date")
    return datetime.strptime(s,"%Y%m%d").date()
def money(x):return float(round(x,2)) if x is not None else None
def _next_weekday(d):
    day=date8(d)+timedelta(days=1)
    while day.weekday()>=5:day+=timedelta(days=1)
    return day.strftime("%Y%m%d")

def _signals(days,quotes,as_of):
    ready=[];seen=set();skipped=[]
    for day in sorted(days,key=lambda d:d["D"]):
        d=day["D"];date8(d)
        if d>as_of:continue
        if d in seen:raise ValueError("duplicate nomination date")
        seen.add(d)
        if day.get("status")!="READY" or day.get("forward") is not True:
            skipped.append({"D":d,"reason":"NOT_A_FORWARD_FREEZE"});continue
        t,u=quotes.schedule(d)
        for key,val in (("T",t),("U",u)):
            if day.get(key) is not None and val is not None and day[key]!=val:
                raise ValueError("calendar conflicts with frozen nomination")
        # A dated output without evidence of when the forward ranking was frozen cannot create trades.
        try:
            stamp=datetime.fromisoformat(day["frozen_at"].replace("Z","+00:00"))
            if stamp.tzinfo is None:raise ValueError()
            local=stamp.astimezone(CN)
            # T auction starts at 09:15. An unverified next trading day uses the earliest possible weekday.
            valid=datetime.combine(date8(d),time(15),CN)<=local<datetime.combine(date8(t or _next_weekday(d)),time(9,15),CN)
            if not valid:raise ValueError()
        except (ValueError,TypeError,KeyError,AttributeError):
            skipped.append({"D":d,"reason":"MISSING_OR_LATE_FORWARD_FREEZE"});continue
        if local.date()>date8(as_of):continue
        rows=day["rows"];ranks=[r["profit_rank"] for r in rows]
        if any(type(r) is not int for r in ranks) or sorted(ranks)!=list(range(1,len(rows)+1)):
            raise ValueError("profit nominations must be full contiguous ranks")
        if not rows or len({r["code"] for r in rows})!=len(rows) or not all(CODE.fullmatch(r["code"]) for r in rows):
            raise ValueError("invalid frozen pool")
        ready.append((d,t,u,{r["profit_rank"]:r for r in rows if r["profit_rank"]<=10},
                      {k:day.get(k) for k in ("model_version","frozen_at","upstream_sha","archive_sha")}))
    return ready,skipped

def build_ledger(days,quotes,as_of):
    """Replay immutable ranking days from their pre-auction timestamp; recompute when upstream gaps are filled.
    Missing proof of an entry or earlier sell opportunity blocks further use of those funds.
    A session blocked by a verified limit/suspension can roll to the next verified exchange session.
    A reported NAV includes estimated round-trip cost on open positions.
    """
    date8(as_of)
    signals,skips=_signals(days,quotes,as_of)
    accts=[]
    for rank in range(1,11):
        cash=CAP;real=Dec(0);pos=None;mark=None;exposure_unknown=False
        trades=[];hist=[];pending={};start=signals[0][0] if signals else as_of
        todo=set([as_of,*[d for d in quotes.sessions if start<=d<=as_of]])
        for d,t,u,rs,receipt in signals:
            if rank not in rs:continue
            r=rs[rank];order={"D":d,"T":t,"U":u,"freeze":receipt,"rank":rank,"code":r["code"],"name":r.get("name"),"status":"PENDING_T",
                    "qty":None,"buy_price":None,"sell_date":None,"sell_price":None,"sell_time":None,"bar_end":None,
                    "pnl":None,"net_return":None,"planned_exit_clock":policy_for_exit_date(u) if u else None}
            trades.append(order);todo.add(d)
            target=t or _next_weekday(d)
            if target<=as_of:
                if target in pending:raise ValueError("ambiguous nominations for one session")
                todo.add(target);pending[target]=order
        last=None
        def status():
            if not pos:return "CASH"
            return pos["order"]["status"]
        for day in sorted(todo):
            order=pending.get(day)
            if order is not None:
                if pos is not None:
                    # An unknown prior outcome makes the downstream investment path unknowable too.
                    order["status"]="PRIOR_EVIDENCE_MISSING" if exposure_unknown else "SKIPPED_OCCUPIED"
                elif not order["T"]:
                    order["status"]="CALENDAR_PENDING"
                    exposure_unknown=True;pos={"order":order,"nominal":None};mark=None
                else:
                    q=quotes.entry(day,order["code"])
                    if hasattr(quotes,"evidence"):order["entry_evidence"]=quotes.evidence(day,order["code"],False)
                    if q["state"]=="NO_FILL":
                        order.update(status="NO_FILL",reason=q["reason"],pnl=0.0,net_return=0.0)
                    elif q["state"]=="UNKNOWN":
                        order.update(status="ENTRY_UNKNOWN",reason=q["reason"])
                        pos={"order":order,"nominal":None};mark=None;exposure_unknown=True
                    elif q["state"]=="FILLED":
                        qty=int(min(cash,CAP)/(q["upper"]*(1+COST)*100))*100
                        if qty==0:order.update(status="NO_LOT",pnl=0.0,net_return=0.0)
                        else:
                            nom=q["price"]*qty;cash-=nom
                            order.update(status="OPEN",qty=qty,buy_price=float(q["price"]),principal=money(nom))
                            pos={"order":order,"nominal":nom,"factor":Dec(1),"prev":q["close"],"last":day}
                            mark=qty*q["close"]-nom*COST
                    else:raise ValueError("invalid entry state")
            if pos and not exposure_unknown and day>pos["last"]:
                p=pos["order"];up=p["U"];c=p["code"]
                next_day=quotes.next_session(pos["last"])
                if next_day is None:
                    # A future trading calendar may not be available over a holiday. Never skip potential fills.
                    if day>=_next_weekday(pos["last"]):
                        p.update(status="CALENDAR_PENDING",reason="NEXT_SESSION_UNKNOWN")
                        exposure_unknown=True;mark=None
                elif day>=next_day:
                    if day!=next_day or up is None or day<up:
                        p.update(status="CALENDAR_PENDING",reason="NO_VERIFIED_CONTINUITY")
                        exposure_unknown=True;mark=None
                    else:
                        clock=p["planned_exit_clock"] if day==up else "09:30"
                        ex=quotes.exit(day,c,clock);state=ex["state"]
                        if hasattr(quotes,"evidence"):p.setdefault("exit_evidence",{})[day]=quotes.evidence(day,c,True)
                        if state=="UNKNOWN":
                            p.update(status="EXIT_UNKNOWN",reason=ex["reason"]);mark=None;exposure_unknown=True
                        elif state in ("BLOCKED","SOLD"):
                            if not ex.get("suspended"):
                                pos["factor"]*=pos["prev"]/ex["reference"];pos["prev"]=ex["close"]
                            nom=pos["nominal"];qty=p["qty"]
                            if state=="BLOCKED":
                                p.update(status="HELD_BLOCKED",reason=ex["reason"]);pos["last"]=day
                                mark=qty*pos["prev"]*pos["factor"]-nom*COST
                            else:
                                pnl=qty*ex["price"]*pos["factor"]-nom*(1+COST)
                                cash+=nom+pnl;real+=pnl
                                end=ex["bar_end"]
                                clock_time=(datetime.strptime(end,"%H:%M:%S")-timedelta(minutes=1)).strftime("%H:%M:%S") if end!="15:00:00" else end
                                p.update(status="CLOSED",reason=ex["reason"],sell_date=day,sell_time=clock_time,bar_end=end,
                                        sell_price=float(ex["price"]),reference_multiplier=float(pos["factor"]),pnl=money(pnl),
                                        net_return=float(pnl/nom),cost=money(nom*COST))
                                pos=None;mark=None
                        else:raise ValueError("invalid exit state")
            nav=None if exposure_unknown else (cash+(mark if pos else 0))
            # After an unverified exit the broker-like free cash is unknown, even if last confirmed cash is available.
            last=dict(date=day,nav=money(nav),cash=None if exposure_unknown else money(cash),realized_pnl=money(real),status=status())
            hist.append(last)
        nav=last["nav"]
        accts.append(dict(rank=rank,initial_cash=float(CAP),cash=last["cash"],last_confirmed_cash=money(cash),nav=nav,
                          realized_pnl=money(real),return_pct=(nav/float(CAP)-1)*100 if nav is not None else None,
                          open_positions=[dict(pos["order"])] if pos else [],history=hist,trades=trades,status=status(),
                          closed_count=sum(t["status"]=="CLOSED" for t in trades)))
    return dict(schema="dc30.cascade.paper.v1",as_of=as_of,accounts=accts,skipped_days=skips,forward_dates=len(signals),
                currency="CNY",round_trip_cost_rate=float(COST),entry="auction_open_proxy_no_upper_limit_fill",
                source_repo="njedu2023-prog/a-share-top3-data",broker_execution=False)
