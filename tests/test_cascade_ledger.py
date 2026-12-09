"""Ledger contract tests. No network, production secrets, or external prices."""
import csv
import json
import sys
import unittest
from datetime import datetime
from decimal import Decimal as N
from pathlib import Path
from tempfile import TemporaryDirectory

from cascade.ledger import build_ledger
from cascade.quotes import SourceQuotes

C="600001.SH"
S="000002.SZ"
class BookQuotes:
    sessions=["20261204","20261207","20261208","20261209","20261210","20261211"]
    def __init__(self): self.x={};self.ent={};self.calls=[]
    def next_session(self,d):
        if d not in self.sessions:return None
        ix=self.sessions.index(d)+1
        return self.sessions[ix] if ix<len(self.sessions) else None
    def schedule(self,d):
        t=self.next_session(d);return t,self.next_session(t)
    def entry(self,d,c):
        return self.ent.get((d,c),dict(state="FILLED",price=N(10),upper=N(11),close=N(10)))
    def exit(self,d,c,clock):
        self.calls.append((d,c,clock))
        return self.x.get((d,c),dict(state="SOLD",reason="VERIFIED_MINUTE_PROXY",bar_end="13:02:00",
                                    price=N(11),reference=N(10),close=N(11)))

def forward(d,codes=(C,S)):
    return dict(D=d,forward=True,status="READY",frozen_at=datetime.strptime(d,"%Y%m%d").strftime("%Y-%m-%dT18:45:00+08:00"),
                rows=[dict(code=c,name=c,profit_rank=i+1,promotion_rank=len(codes)-i) for i,c in enumerate(codes)])

class LedgerTests(unittest.TestCase):
    def test_money_and_independent_slots(self):
        q=BookQuotes();ds=[forward("20261204"),forward("20261207"),forward("20261208")]
        q.ent["20261207",S]=dict(state="NO_FILL",reason="OPEN_AT_UPPER_LIMIT")
        a,b,*rest=build_ledger(ds,q,"20261209")["accounts"]
        self.assertEqual([x["status"] for x in a["trades"]],["CLOSED","CLOSED","OPEN"])
        self.assertEqual(a["trades"][0]["qty"],9000);self.assertEqual(a["trades"][0]["pnl"],8595.)
        self.assertEqual(a["cash"],227190.);self.assertEqual(a["realized_pnl"],17190.)
        self.assertEqual([x["status"] for x in b["trades"]],["NO_FILL","CLOSED","OPEN"])
        self.assertEqual(b["nav"],308190.);self.assertEqual(len(rest),8)
        self.assertTrue(all(x["nav"]==0 and len(x["trades"])==0 for x in rest))
        self.assertEqual(a["trades"][0]["sell_time"],"13:01:00")
    def test_gap_never_look_through(self):
        q=BookQuotes();d=forward("20261204",(C,));q.x["20261208",C]=dict(state="UNKNOWN",reason="MINUTE_GAP")
        a=build_ledger([d,forward("20261208",(C,))],q,"20261210")["accounts"][0]
        self.assertIsNone(a["nav"]);self.assertIsNone(a["cash"]);self.assertEqual(len(q.calls),2)
        self.assertEqual([t["status"] for t in a["trades"]],["EXIT_UNKNOWN","CLOSED"])
    def test_overlap_same_code_is_two_tickets_and_replay_is_idempotent(self):
        q=BookQuotes();ds=[forward("20261204",(C,)),forward("20261207",(C,))]
        q.x["20261208",C]=dict(state="BLOCKED",reason="HALTED",suspended=True)
        first=build_ledger(ds,q,"20261208")
        a=first["accounts"][0]
        self.assertEqual(a["open_count"],2)
        self.assertEqual([t["qty"] for t in a["open_positions"]],[9000,9000])
        self.assertEqual(a["allocated_capital"],200000.)
        self.assertEqual(first,build_ledger(ds,q,"20261208"))
        later=build_ledger(ds,q,"20261209")["accounts"][0]
        self.assertEqual(later["closed_count"],2)
        self.assertEqual(later["realized_pnl"],sum(t["pnl"] for t in later["trades"]))
    def test_unknown_entry_does_not_block_next_ticket(self):
        q=BookQuotes();q.ent["20261207",C]=dict(state="UNKNOWN",reason="MISSING")
        a=build_ledger([forward("20261204",(C,)),forward("20261207",(C,))],q,"20261209")["accounts"][0]
        self.assertEqual([t["status"] for t in a["trades"]],["ENTRY_UNKNOWN","CLOSED"])
        self.assertIsNone(a["trades"][0]["pnl"]);self.assertEqual(a["realized_pnl"],8595.)
    def test_entry_unknown_no_zero(self):
        q=BookQuotes();q.ent["20261207",C]=dict(state="UNKNOWN",reason="ENTRY_EVIDENCE_MISSING")
        a=build_ledger([forward("20261204",(C,))],q,"20261208")["accounts"][0]
        self.assertIsNone(a["nav"]);self.assertIsNone(a["trades"][0]["net_return"])
    def test_blocked_roll_and_adjust(self):
        q=BookQuotes();q.x["20261208",C]=dict(state="BLOCKED",reason="ALL_DAY_AT_LOWER_LIMIT",reference=N(5),close=N("4.5"))
        q.x["20261209",C]=dict(state="SOLD",reason="VERIFIED_MINUTE_PROXY",reference=N("4.5"),close=N("5.3"),price=N("5.3"),bar_end="09:31:00")
        a=build_ledger([forward("20261204",(C,)),forward("20261208",(C,))],q,"20261209")["accounts"][0]
        self.assertEqual(q.calls,[("20261208",C,"13:01"),("20261209",C,"09:30")])
        self.assertEqual(a["trades"][0]["reference_multiplier"],2.);self.assertEqual(a["trades"][0]["pnl"],4995)
        self.assertEqual(a["trades"][1]["status"],"OPEN")
    def test_frozen_time_and_replay(self):
        d=forward("20261204");q=BookQuotes()
        for overrides in [dict(status="BACKTEST"),dict(forward=False),dict(frozen_at="2026-12-07T09:15:00+08:00"),dict(frozen_at="2026-12-04T06:00:00Z"),dict(frozen_at="2026-12-04T18:00:00")]:
            for a in build_ledger([{**d,**overrides}],q,"20261210")["accounts"]:
                self.assertEqual(a["trades"],[])
        with self.assertRaises(ValueError): build_ledger([{**d,"T":"20261206"}],q,"20261210")
        b=build_ledger([d],q,"20261204")["accounts"][0];self.assertEqual(b["trades"][0]["status"],"PENDING_T");self.assertEqual(b["nav"],0.)
        self.assertEqual(build_ledger([d],q,"20261203")["forward_dates"],0)
    def test_legacy_exit_policy(self):
        q=BookQuotes();q.sessions=["20261202","20261203","20261204"]
        build_ledger([forward("20261202",(C,))],q,"20261204")
        self.assertEqual(q.calls,[("20261204",C,"10:00")])
    def test_source_quote_minute_mismatch_and_gap(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp); archive=root/"archive";raw=root/"data/raw";d="20261208"
            def write(p,d):
                p.parent.mkdir(parents=True,exist_ok=True)
                with p.open("w",newline="") as f:
                    w=csv.DictWriter(f,fieldnames=d[0]);w.writeheader();w.writerows(d)
            def cal(d,nextdays):
                p=archive/"calendar"/(d+".json");p.parent.mkdir(parents=True,exist_ok=True)
                ds=[dict(cal_date=x,is_open=y) for x,y in nextdays];opens=[x for x,y in nextdays if y==1]
                p.write_text(json.dumps(dict(provider="trade_cal",exchange="SSE",D=d,T=opens[1],U=opens[2],days=ds)))
            cal("20261204",[("20261204",1),("20261205",0),("20261206",0),("20261207",1),("20261208",1)])
            loc=raw/d[:4]/d;write(loc/"daily.csv",[dict(ts_code=C,trade_date=d,vol=100,open=10,high=11,low=10,close=11,pre_close=10)])
            write(loc/"stk_limit.csv",[dict(ts_code=C,trade_date=d,up_limit=11,down_limit=9)])
            def bar(minute,px=10):
                return dict(ts_code=C,trade_time="2026-12-08 "+minute,open=px,high=px,low=px,close=px,vol=100)
            ap=archive/"sessions"/d/"minute"/"1min"/(C+".csv");rp=loc/"minute"/"1min"/(C+".csv")
            write(ap,[bar("13:01:00",11),bar("13:03:00",10)])
            q=SourceQuotes(root,archive);self.assertEqual(q.schedule("20261204"),("20261207",d))
            self.assertEqual(q.exit(d,C,"13:01")["state"],"UNKNOWN");write(ap,[bar("13:02:00",10)])
            self.assertEqual(q.exit(d,C,"13:01")["price"],10)
            write(rp,[bar("13:02:00",11)])
            self.assertEqual(q.exit(d,C,"13:01")["reason"],"CONFLICTING_MINUTE")
