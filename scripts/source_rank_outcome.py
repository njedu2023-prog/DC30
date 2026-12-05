"""Price a D-day list from the pinned a-share-top3-data tree, without network access.

slot_return is decimal net on equal notional. An unknown return is always None.
The scheduled exit is an instruction time. At 13:01 the first eligible bar ends at 13:02.
A sparse source must never advance the clock over an unobserved sell opportunity.
"""
import csv
import math
import sys
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path

src = str(Path(__file__).resolve().parents[1] / 'src')
if src not in sys.path:
    sys.path.insert(0, src)
from dc30.exit_policy import CURRENT_EXIT_CLOCK, LEGACY_EXIT_CLOCK, TIMEZONE, first_bar_end, policy_for_exit_date

COST = .0045
DATED_POLICY = 'by-exit-date'
EXIT_POLICIES = (CURRENT_EXIT_CLOCK, LEGACY_EXIT_CLOCK, DATED_POLICY)


def _num(v):
    try:
        x = float(v)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None


def _positive(v):
    x = _num(v)
    return x if x is not None and x > 0 else None


def cents(x):
    v=_positive(x)
    return int(math.floor(v*100+.50000001)) if v is not None else None


def reference(r):
    """Get day reference. Missing direct values require a unique cent quote from same-day data."""
    p=_positive(r.get('pre_close'))
    if p is not None:
        return (p,'reported') if abs(p*100-round(p*100))<1e-5 else (None,'invalid')
    cl=_positive(r.get('close'));pct=_num(r.get('pct_chg'))
    if not cl or pct is None or pct<=-100:return None,'unknown'
    guess=cents(cl/(1+pct/100))
    if not guess:return None,'unknown'
    def possible(n):
        return n>0 and abs((cl/(n/100)-1)*100-pct)<=.00005001
    if possible(guess) and not possible(guess-1) and not possible(guess+1):
        return guess/100,'inferred_verified'
    return None,'unverified'


def matched_limit_pair(ref, lim, percentages=(5,10)):
    """Require upper AND lower raw exchange limits to match one main-board regime to the cent."""
    n=cents(ref)
    if n is None:return False
    u,l=_positive(lim.get('up_limit')),_positive(lim.get('down_limit'))
    if not u or not l or l>=u or any(abs(x*100-round(x*100))>1e-5 for x in (u,l)):return False
    return any(cents(u)==(n*(100+k)+50)//100 and cents(l)==(n*(100-k)+50)//100 for k in percentages)


def _raw(root):
    root = Path(root)
    return root / 'data' / 'raw' if (root / 'data' / 'raw').is_dir() else root


def _dir(root, d):
    return root / d[:4] / d


@lru_cache(maxsize=16)
def _daily_file(p, d):
    if not p.is_file():
        return {}
    with p.open(encoding='utf-8-sig', newline='') as f:
        by_code = {}
        for r in csv.DictReader(f):
            c = r.get('ts_code')
            if not c or r.get('trade_date') != d:
                continue
            # Even identical duplicate rows cannot independently identify a record.
            by_code[c] = None if c in by_code else r
        return by_code


def _calendar(root):
    return sorted({p.name for p in root.glob('[0-9][0-9][0-9][0-9]/*')
                   if p.is_dir() and len(p.name) == 8 and p.name.isdigit()})


def _next(ds, d, allow_calendar_gaps):
    if not d or d not in ds:
        return None
    i = ds.index(d)
    if i + 1 == len(ds):
        return None
    n = ds[i+1]
    if not allow_calendar_gaps:
        # A missing weekday could have been a trading day. The dated folder
        # inventory alone does not establish exchange holidays.
        k = datetime.strptime(d, '%Y%m%d').date()+timedelta(days=1)
        end = datetime.strptime(n, '%Y%m%d').date()
        while k < end:
            if k.weekday() < 5:
                return None
            k += timedelta(days=1)
    return n


def _sell_grid(clock=CURRENT_EXIT_CLOCK):
    first = first_bar_end(clock)
    # Frozen morning research treated each provider timestamp up to 15:00 as
    # a minute-open proxy. Preserve that exact historical replay when requested.
    legacy = clock == LEGACY_EXIT_CLOCK
    for a, b in ((571, 690), (781, 900 if legacy else 897)):
        for m in range(a, b+1):
            tm = f'{m//60:02}:{m%60:02}'
            if tm >= first:
                yield tm + ':00'
    if not legacy:
        # 14:57–15:00 is one closing auction. Its confirmed match is at 15:00.
        yield '15:00:00'


def _bars(path, d, code):
    if not path.is_file():
        return {}
    dotted = date(int(d[:4]),int(d[4:6]),int(d[6:])).isoformat()
    out = {}
    with path.open(encoding='utf-8-sig', newline='') as f:
        for r in csv.DictReader(f):
            stamp = r.get('trade_time','')
            if r.get('ts_code') != code or not stamp.startswith(dotted+' '):
                continue
            t = stamp[11:]
            out[t] = None if t in out else r
    return out


def _between(x, lo, hi):
    return x is not None and lo is not None and hi is not None and lo-1e-7 <= x <= hi+1e-7


def label_day(repo_root, D, codes, *, calendar=None, cost=COST, asof=None,
              calendar_verified=False, exit_clock=CURRENT_EXIT_CLOCK):
    """Return {ts_code: outcome} for every input code, without censoring failures.

    Accept the checkout root or its data/raw/ directory. The optional calendar
    gives actual or archived session dates (YYYYMMDD); unknown weekdays between
    folders block adjacency unless calendar_verified=True asserts that supplied
    dates form a complete exchange calendar from this source. Never assert that
    flag for a sorted archive directory listing. asof caps all observations.
    Daily positive volume and valid open are the specified entry proxy; no
    queue/individual order fill is claimed. Zero volume with explicit zero
    amount confirms a no-trade day, a missing stock or file cannot confirm it.
    If no sell opportunity is verifiable through U, return unknown, do not
    assume an overnight sale or a particular price.
    """
    if exit_clock not in EXIT_POLICIES:
        raise ValueError('unknown DC30 exit policy: ' + str(exit_clock))
    root = _raw(repo_root)
    if not (0 <= cost < 1):
        raise ValueError('invalid round-trip cost')
    if calendar_verified and calendar is None:
        raise ValueError('an explicitly verified calendar is required')
    D = str(D)
    ds = sorted(set(map(str,calendar))) if calendar is not None else _calendar(root)
    T = _next(ds, D, calendar_verified)
    U = _next(ds, T, calendar_verified)
    # Fixed clock = homogeneous labels for retraining; dated policy = ledger.
    # Without U a dated instruction is still unknown and no sale may settle.
    clock = ((policy_for_exit_date(U) if U else None)
             if exit_clock == DATED_POLICY else exit_clock)
    first = first_bar_end(clock) if clock else None
    def file(d,f):
        if d is None or (asof and d>str(asof)):
            return {}
        return _daily_file(_dir(root,d)/f, d)
    td,tl=file(T,'daily.csv'),file(T,'stk_limit.csv')
    ud,ul=file(U,'daily.csv'),file(U,'stk_limit.csv')
    ans = {}
    for code in codes:
        o = dict(date=D,ts_code=code,T=T,U=U,status='T_DATE_UNKNOWN',known_date=None,
                 slot_return=None,net_return=None,gross_return=None,filled=None,entry_price=None,exit_price=None,
                 exit_date=None,exit_time=None,exit_bar_end=None,planned_exit_clock=clock,
                 first_exit_bar_end=first,exit_timezone=TIMEZONE,reference_multiplier=None,reference_origin=None)
        ans[code] = o
        def fail(s):
            o['status']=s
        def no_buy(s):
            o.update(status=s,known_date=T,slot_return=0.0,filled=False)
        if not T or (asof and T>str(asof)):
            continue
        day = td.get(code)
        if not day:
            fail('T_DAILY_UNKNOWN'); continue
        vol = _num(day.get('vol'))
        if vol == 0 and _num(day.get('amount')) == 0:
            no_buy('T_CONFIRMED_ZERO_VOLUME'); continue
        op,tc = _positive(day.get('open')),_positive(day.get('close'))
        dhi,dlo = _positive(day.get('high')),_positive(day.get('low'))
        cap = _positive((tl.get(code) or {}).get('up_limit'))
        floor = _positive((tl.get(code) or {}).get('down_limit'))
        if vol is None or vol<=0 or not cap or not floor or cap<=floor or not _between(op,floor,cap) or not _between(op,dlo,dhi):
            fail('T_PRICE_VOLUME_OR_LIMIT_UNKNOWN'); continue
        if abs(op-cap)<1e-7:
            no_buy('T_OPEN_LIMIT_UP'); continue
        o.update(filled=True,entry_price=op)
        if not U or (asof and U>str(asof)):
            fail('U_DATE_UNKNOWN'); continue
        sell = ud.get(code) or {}; lim = ul.get(code) or {}
        ref, origin = reference(sell)
        if origin=='inferred_verified':
            if matched_limit_pair(ref,lim):
                origin='inferred_unique_cent_and_limit_pair'
            else:
                ref=None;origin='rejected_unmatched_limit_pair'
        o['reference_origin']=origin
        low_limit,high_limit = _positive(lim.get('down_limit')),_positive(lim.get('up_limit'))
        slow,shi = _positive(sell.get('low')),_positive(sell.get('high'))
        uv = _positive(sell.get('vol'))
        if not tc or not ref or not _between(tc,dlo,dhi):
            fail('U_REFERENCE_UNKNOWN'); continue
        if not uv or not low_limit or not high_limit or low_limit>=high_limit or not slow or not shi:
            fail('U_TRADE_OR_LIMIT_UNKNOWN'); continue
        bars = _bars(_dir(root,U)/'minute'/'1min'/(code+'.csv'),U,code)
        for tm in _sell_grid(clock):
            b=bars.get(tm)
            if not b:
                fail('U_MINUTE_GAP');break
            bv=_num(b.get('vol'))
            if bv is None or bv<0:
                fail('U_MINUTE_INVALID');break
            if bv==0:
                continue
            auction = clock != LEGACY_EXIT_CLOCK and tm == '15:00:00'
            px=_positive(b.get('close' if auction else 'open'))
            if auction:
                official=_positive(sell.get('close'))
                if px is None or official is None or abs(px-official)>1e-7:
                    fail('U_CLOSING_AUCTION_UNVERIFIED');break
            if not _between(px,low_limit,high_limit) or not _between(px,slow,shi) or not _between(px,_positive(b.get('low')),_positive(b.get('high'))):
                fail('U_MINUTE_INVALID');break
            if px<=low_limit+1e-7:
                continue
            # Share-count/wealth bridge across corporate actions: prior actual
            # close divided by today's ex-right reference, applied to exit price.
            factor = tc/ref
            gross = px*factor/op-1
            o.update(status='CLOSED',known_date=U,exit_date=U,exit_time=tm,exit_bar_end=tm,
                     exit_price=px,reference_multiplier=factor,gross_return=gross,
                     net_return=gross-cost,slot_return=gross-cost)
            break
        else:
            fail('U_NO_VERIFIED_EXIT_THROUGH_CLOSE')
    return ans
