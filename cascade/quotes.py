"""Read-only market evidence supplied by immutable a-share-top3-data checkouts."""
from __future__ import annotations
import json
from datetime import datetime, timedelta
from decimal import Decimal as Dec
from pathlib import Path

from scripts.source_rank_outcome import _bars, _daily_file, _sell_grid, matched_limit_pair, reference


def _d(value):
    try:
        v = Dec(str(value))
        return v if v.is_finite() else None
    except ArithmeticError:
        return None


def _day(key):
    return datetime.strptime(key, "%Y%m%d").date()


def _span(d, e):
    while d <= e:
        yield d.strftime("%Y%m%d")
        d += timedelta(days=1)


class SourceQuotes:
    """Both roots refer to the same upstream. Prices are proxies; never infer order fills."""
    def __init__(self, main_root, archive_root=None):
        from cascade.source import Source
        def pinned(root):
            if root is None:return None
            if isinstance(root,Source):return root
            return Source(root) if (Path(root)/".git").exists() else None
        self._main=pinned(main_root);self._archive=pinned(archive_root)
        self._verified=set()
        r = self._main.path if self._main else Path(main_root)
        self.raw = r / "data/raw" if (r / "data/raw").is_dir() else r
        self.archive = None
        if archive_root:
            r = self._archive.path if self._archive else Path(archive_root)
            self.archive = r / "data/dc30_exit_archive" if (r / "data/dc30_exit_archive").is_dir() else r
        self.calendar = {}
        if self.archive:
            for p in sorted((self.archive / "calendar").glob("*.json")):
                self._check(p,self._archive)
                j = json.loads(p.read_bytes())
                if j.get("exchange") != "SSE" or j.get("provider") != "trade_cal":
                    raise ValueError("unexpected exchange calendar")
                ds = j["days"]
                if not ds or not all(str(x["is_open"]) in ("1","0") for x in ds):
                    raise ValueError("invalid calendar records")
                sequence = [x["cal_date"] for x in ds]
                if sequence != list(_span(_day(sequence[0]), _day(sequence[-1]))):
                    raise ValueError("nonconsecutive calendar")
                traded = [x["cal_date"] for x in ds if int(x["is_open"])]
                if traded[:3] != [j["D"],j["T"],j["U"]] or p.stem != j["D"]:
                    raise ValueError("unverified calendar mapping")
                for x in ds:
                    d, op = x["cal_date"], bool(int(x["is_open"]))
                    if d in self.calendar and self.calendar[d] != op:
                        raise ValueError("conflicting exchange calendar")
                    self.calendar[d] = op
        # Observed dated market file proves it was a session; absence cannot prove closure.
        for p in self.raw.glob("[0-9][0-9][0-9][0-9]/[0-9]*/daily.csv"):
            d=p.parent.name
            if len(d)!=8 or not d.isdigit(): continue
            if self._main and p.relative_to(self._main.path).as_posix() not in self._main.index:continue
            if self.calendar.get(d) is False:
                raise ValueError("quotes on a stated exchange holiday")
            self.calendar[d]=True
        self.sessions = sorted(d for d,v in self.calendar.items() if v)

    def _check(self,path,repo):
        if repo is None or path is None:return
        key=path.relative_to(repo.path).as_posix();token=(repo.head,key)
        if token in self._verified:return
        blob=repo.read(key)
        if blob is None and path.exists():raise ValueError("untracked quote file: "+key)
        self._verified.add(token)

    def next_session(self,d):
        if not d or not self.calendar.get(d): return None
        for i in range(1, 40):
            t=_day(d)+timedelta(days=i);s=t.strftime("%Y%m%d")
            if self.calendar.get(s):return s
            if s not in self.calendar and t.weekday()<5:return None
        return None

    def schedule(self,d):
        t=self.next_session(d)
        return t,self.next_session(t) if t else None

    def evidence(self,d,c,minutes=False):
        """Reference any pinned source blobs used for reproducing this settlement."""
        main_keys=[f"data/raw/{d[:4]}/{d}/"+n for n in ("daily.csv","stk_limit.csv")]
        if minutes:main_keys.append(f"data/raw/{d[:4]}/{d}/minute/1min/{c}.csv")
        arch_key=f"data/dc30_exit_archive/sessions/{d}/minute/1min/{c}.csv"
        blobs={k:self._main.index[k] for k in main_keys if self._main and k in self._main.index}
        if minutes and self._archive and arch_key in self._archive.index:blobs[arch_key]=self._archive.index[arch_key]
        return blobs

    def _rows(self,d,c):
        where=self.raw/d[:4]/d
        for name in ("daily.csv","stk_limit.csv"):self._check(where/name,self._main)
        return (_daily_file(where/"daily.csv",d).get(c) or {},_daily_file(where/"stk_limit.csv",d).get(c) or {})

    def entry(self,d,c):
        s,m=self._rows(d,c);v=_d(s.get("vol")); amt=_d(s.get("amount"))
        if v==0 and amt==0:return {"state":"NO_FILL","reason":"HALTED"}
        op,lo,hi,cl=(_d(s.get(k)) for k in ("open","low","high","close"))
        low,up=(_d(m.get(k)) for k in ("down_limit","up_limit"))
        if any(x is None or x<=0 for x in (op,lo,hi,cl,low,up,v)) or not (low<=lo<=op<=hi<=up and lo<=cl<=hi and low<up):
            return {"state":"UNKNOWN","reason":"ENTRY_EVIDENCE_MISSING"}
        if op==up:return {"state":"NO_FILL","reason":"OPEN_AT_UPPER_LIMIT"}
        return {"state":"FILLED","price":op,"upper":up,"close":cl}

    def exit(self,d,c,clock):
        s,m=self._rows(d,c);v=_d(s.get("vol"));amt=_d(s.get("amount"))
        if v==0 and amt==0:
            return {"state":"BLOCKED","reason":"HALTED","suspended":True}
        lo,hi,cl=(_d(s.get(k)) for k in ("low","high","close"))
        low,up=(_d(m.get(k)) for k in ("down_limit","up_limit"))
        ref,origin=reference(s);ref=_d(ref)
        if any(k is None or k<=0 for k in (lo,hi,cl,low,up,ref,v)) or not (low<=lo<=cl<=hi<=up and low<up):
            return {"state":"UNKNOWN","reason":"EXIT_DAILY_EVIDENCE_MISSING"}
        if origin=="inferred_verified" and not matched_limit_pair(float(ref),m):
            return {"state":"UNKNOWN","reason":"AMBIGUOUS_EX_RIGHTS_REFERENCE"}
        common={"close":cl,"reference":ref}
        if lo==hi==low:
            return dict(state="BLOCKED",reason="ALL_DAY_AT_LOWER_LIMIT",**common)
        regular=self.raw/d[:4]/d/"minute"/"1min"/(c+".csv")
        extra=self.archive/"sessions"/d/"minute"/"1min"/(c+".csv") if self.archive else None
        self._check(regular,self._main);self._check(extra,self._archive)
        reg=_bars(regular,d,c); arc=_bars(extra,d,c) if extra else {}
        grid=list(_sell_grid(clock)) if clock!="09:30" else (
            [f"{i//60:02}:{i%60:02}:00" for i in list(range(571,691))+list(range(781,898))]+["15:00:00"])
        for tm in grid:
            a,b=reg.get(tm),arc.get(tm)
            if (tm in reg and not a) or (tm in arc and not b):
                return dict(state="UNKNOWN",reason="DUPLICATE_MINUTE",**common)
            if a and b and any(_d(a.get(k))!=_d(b.get(k)) for k in ("open","high","low","close","vol")):
                return dict(state="UNKNOWN",reason="CONFLICTING_MINUTE",**common)
            rec=b or a
            if not rec:return dict(state="UNKNOWN",reason="MINUTE_GAP",**common)
            vol=_d(rec.get("vol"))
            if vol is None or vol<0:return dict(state="UNKNOWN",reason="INVALID_MINUTE",**common)
            if vol==0:continue
            auction=tm=="15:00:00"
            bl,bh,px=(_d(rec.get(k)) for k in ("low","high","close" if auction else "open"))
            if (any(p is None for p in (bl,bh,px)) or not (lo<=bl<=px<=bh<=hi)
                    or (auction and px!=cl)):
                return dict(state="UNKNOWN",reason="INVALID_MINUTE",**common)
            if px==low:continue
            return dict(state="SOLD",price=px,bar_end=tm,reason="VERIFIED_MINUTE_PROXY",**common)
        return dict(state="BLOCKED",reason="NO_SELLABLE_MINUTE",**common)
