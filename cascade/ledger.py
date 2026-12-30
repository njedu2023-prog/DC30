"""Ten isolated deterministic paper accounts. All numbers returned by this module are JSON-safe."""
from __future__ import annotations

import re
from datetime import datetime,timedelta,time
from decimal import Decimal as Dec
from zoneinfo import ZoneInfo
from src.dc30.exit_policy import policy_for_exit_date

SCHEMA="dc30.cascade.paper.v2"
FUNDING="independent_budget_per_nomination"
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

def _signals(days,quotes,as_of,visible_at=None):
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
        # A pre-auction recovery may freeze D after midnight. Only nominations
        # are visible at that time. Quotes and simulated fills stay capped at D.
        if visible_at is None:
            if local.date()>date8(as_of):continue
        elif local>visible_at:continue
        rows=day["rows"];ranks=[r["profit_rank"] for r in rows]
        if any(type(r) is not int for r in ranks) or sorted(ranks)!=list(range(1,len(rows)+1)):
            raise ValueError("profit nominations must be full contiguous ranks")
        if not rows or len({r["code"] for r in rows})!=len(rows) or not all(CODE.fullmatch(r["code"]) for r in rows):
            raise ValueError("invalid frozen pool")
        ready.append((d,t,u,{r["profit_rank"]:r for r in rows if r["profit_rank"]<=10},
                      {k:day.get(k) for k in ("model_version","frozen_at","upstream_sha","archive_sha")}))
    return ready,skipped

def _enter(order, quotes, day):
    """Return a position for this nomination only. None means a confirmed non-fill."""
    if not order["T"]:
        order.update(status="CALENDAR_PENDING",reason="ENTRY_SESSION_UNKNOWN")
        return {"order":order,"mark":None}
    c=order["code"]
    q=quotes.entry(day,c)
    if hasattr(quotes,"evidence"):order["entry_evidence"]=quotes.evidence(day,c,False)
    if q["state"]=="NO_FILL":
        order.update(status="NO_FILL",reason=q["reason"],pnl=0.0,net_return=0.0)
        return None
    if q["state"]=="UNKNOWN":
        order.update(status="ENTRY_UNKNOWN",reason=q["reason"])
        return {"order":order,"mark":None}
    if q["state"]!="FILLED":raise ValueError("invalid entry state")
    qty=int(CAP/(q["upper"]*(1+COST)*100))*100
    if not qty:
        order.update(status="NO_LOT",pnl=0.0,net_return=0.0)
        return None
    nom=q["price"]*qty
    order.update(status="OPEN",qty=qty,buy_price=float(q["price"]),principal=money(nom))
    return {"order":order,"nominal":nom,"factor":Dec(1),"prev":q["close"],"last":day,
            "mark":qty*q["close"]-nom*COST}

def _advance(pos,quotes,day):
    """Advance one ticket, at most once for a verified session."""
    if pos["mark"] is None or day<=pos["last"]:return
    p=pos["order"];up=p["U"];c=p["code"];nxt=quotes.next_session(pos["last"])
    if nxt is None:
        if day>=_next_weekday(pos["last"]):
            p.update(status="CALENDAR_PENDING",reason="NEXT_SESSION_UNKNOWN");pos["mark"]=None
        return
    if day<nxt:return
    if day!=nxt or up is None or day<up:
        p.update(status="CALENDAR_PENDING",reason="NO_VERIFIED_CONTINUITY");pos["mark"]=None
        return
    ex=quotes.exit(day,c,p["planned_exit_clock"] if day==up else "09:30")
    if hasattr(quotes,"evidence"):p.setdefault("exit_evidence",{})[day]=quotes.evidence(day,c,True)
    if ex["state"]=="UNKNOWN":
        p.update(status="EXIT_UNKNOWN",reason=ex["reason"]);pos["mark"]=None
        return
    if ex["state"] not in ("BLOCKED","SOLD"):raise ValueError("invalid exit state")
    if not ex.get("suspended"):
        pos["factor"]*=pos["prev"]/ex["reference"];pos["prev"]=ex["close"]
    qty=p["qty"];nom=pos["nominal"]
    if ex["state"]=="BLOCKED":
        p.update(status="HELD_BLOCKED",reason=ex["reason"]);pos["last"]=day
        pos["mark"]=qty*pos["prev"]*pos["factor"]-nom*COST
        return
    pnl=qty*ex["price"]*pos["factor"]-nom*(1+COST)
    end=ex["bar_end"]
    sell_time=(datetime.strptime(end,"%H:%M:%S")-timedelta(minutes=1)).strftime("%H:%M:%S") if end!="15:00:00" else end
    p.update(status="CLOSED",reason=ex["reason"],sell_date=day,sell_time=sell_time,bar_end=end,
             sell_price=float(ex["price"]),reference_multiplier=float(pos["factor"]),pnl=money(pnl),
             net_return=float(pnl/nom),cost=money(nom*COST))

def build_ledger(days,quotes,as_of,*,visible_at=None):
    """Allocate a separate fixed budget on entry day. Never recycle cash between tickets."""
    date8(as_of)
    signals,skips=_signals(days,quotes,as_of,visible_at)
    accts=[]
    for rank in range(1,11):
        cash=real=funded=Dec(0);positions={};trades=[];hist=[];pending={}
        start=signals[0][0] if signals else as_of
        todo={as_of,*[d for d in quotes.sessions if start<=d<=as_of]}
        for d,t,u,rs,receipt in signals:
            if rank not in rs:continue
            r=rs[rank];order={"D":d,"T":t,"U":u,"freeze":receipt,"rank":rank,"promotion_rank":r.get("promotion_rank"),"code":r["code"],"name":r.get("name"),"status":"PENDING_T",
                    "qty":None,"buy_price":None,"sell_date":None,"sell_price":None,"sell_time":None,"bar_end":None,
                    "pnl":None,"net_return":None,"planned_exit_clock":policy_for_exit_date(u) if u else None}
            trades.append(order);todo.add(d)
            target=t or _next_weekday(d)
            if target<=as_of:todo.add(target);pending.setdefault(target,[]).append(order)
        for day in sorted(todo):
            for order in pending.get(day,[]):
                funded+=CAP;cash+=CAP
                pos=_enter(order,quotes,day)
                if pos is not None:
                    positions[order["D"]]=pos
                    cash-=pos.get("nominal",0)
            for d,pos in list(positions.items()):
                _advance(pos,quotes,day)
                if pos["order"]["status"]=="CLOSED":
                    profit=Dec(str(pos["order"]["pnl"]))
                    cash+=pos["nominal"]+profit;real+=profit;del positions[d]
            unknown=any(p["mark"] is None for p in positions.values())
            nav=None if unknown else cash+sum(p["mark"] for p in positions.values())
            state=("UNRESOLVED" if unknown else "CASH" if not positions else
                   next(iter(positions.values()))["order"]["status"] if len(positions)==1 else "OPEN")
            hist.append(dict(date=day,allocated_capital=money(funded),nav=money(nav),cash=None if unknown else money(cash),
                             realized_pnl=money(real),status=state,open_count=sum(p["order"]["qty"] is not None for p in positions.values())))
        last=hist[-1]
        accts.append(dict(rank=rank,ticket_budget=float(CAP),allocated_capital=money(funded),cash=last["cash"],nav=last["nav"],
                          realized_pnl=money(real),open_count=last["open_count"],open_positions=[dict(p["order"]) for p in positions.values()],
                          history=hist,trades=trades,status=last["status"],closed_count=sum(t["status"]=="CLOSED" for t in trades)))
    return dict(schema=SCHEMA,funding_policy=FUNDING,ticket_budget=float(CAP),as_of=as_of,accounts=accts,skipped_days=skips,
                forward_dates=len(signals),currency="CNY",round_trip_cost_rate=float(COST),entry="auction_open_proxy_no_upper_limit_fill",
                source_repo="njedu2023-prog/a-share-top3-data",broker_execution=False)
