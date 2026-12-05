"""D-close technicals for the upstream DC30 daily.csv. Python standard library only.

Use compute_dclose(rows, '20261204', ts_code='000012.SZ', pool_vol=..., pool_amount=...).
Pass an issuer's complete historical raw daily bars, including D. A multi-stock iterable is
accepted when ts_code is explicit. Future bars never enter any calculation. No data I/O.
Relative volumes and amounts compare reported, unadjusted activity, in the original CSV
units, with exactly 5 or 20 preceding trading observations. Optional pool totals are sums
for the SAME D and SAME specified universe and units, supplied by the caller. These are
not turnover, fund-flow, or stock ownership percentages. All return/ratio/share values
and normalized MACD_*_pct are fractions, not multiplied by 100. K, D and J use 0–100
oscillator units (J can leave that range). Indicators have independent warm-up rules.
"""
from __future__ import annotations

from datetime import date
import math


MA_WINDOWS = (5, 10, 20, 30, 60)
FLOW_WINDOWS = (5, 20)


def _date(value):
    if isinstance(value, date):
        return value.strftime('%Y%m%d')
    raw = str(value).strip().replace('-', '')
    if len(raw) != 8 or not raw.isascii() or not raw.isdigit():
        raise ValueError(f'invalid trade_date {value!r}')
    return raw


def _num(value):
    if isinstance(value,bool): return None
    try:
        x=float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return x if math.isfinite(x) else None


def _pos(value):
    x=_num(value)
    return x if x is not None and x>0 else None


def _activity(value):
    x=_num(value)
    return x if x is not None and x>=0 else None


def _bar(r):
    o,h,l,c=(_pos(r.get(k)) for k in ('open','high','low','close'))
    contradiction=(h is not None and l is not None and h<l) or any(
        x is not None and ((h is not None and x>h) or (l is not None and x<l)) for x in (o,c))
    return {'o':o,'h':h,'l':l,'c':None if contradiction else c,'ref':_pos(r.get('pre_close')),
            'vol':_activity(r.get('vol')),'amount':_activity(r.get('amount')),
            'large_order_net_volume':_num(r.get('large_order_net_volume'))}


def _blank(d,code):
    out={'date':d,'ts_code':code,'status':'missing_signal_bar','history_bars':0,'price_bars':0,'kdj_bars':0,
         'price_adjustments':0,'price_break':None,'calendar_break_after':None}
    out.update(dict.fromkeys(['open','high','low','close','pre_close','vol','amount','vol_share','amount_share',
                             'macd_dif_pct','macd_dea_pct','macd_hist_pct','kdj_k','kdj_d','kdj_j','large_order_net_volume']))
    for n in MA_WINDOWS: out.update({f'ma{n}':None,f'bias{n}':None})
    for n in FLOW_WINDOWS: out.update({f'vol_ratio{n}':None,f'amount_ratio{n}':None})
    return out


def _share(x,base):
    base=_pos(base)
    # A purported total materially smaller than the stock cannot define a share.
    if x is None or base is None or x>base*(1+1e-12):return None
    return min(1.,x/base)


def _adjusted(bars):
    """Link each earlier raw OHLC to D prices through each next day's exchange reference.

    Earlier factor is later factor * later.pre_close / earlier.close. Use nothing after D.
    A missing link blocks the older history, not the latest self-contained bars. A row with
    nonpositive/missing close or contradictory observed OHLC cannot anchor an adjustment.
    """
    adjusted=[]; factor=1.;changes=0; later=None; reason=None
    for d,b in reversed(bars):
        close=b['c']
        if close is None:
            reason={'date':d,'reason':'invalid_close_or_ohlc'};break
        if later is not None:
            ld,lb=later
            if lb['ref'] is None:
                reason={'date':ld,'reason':'missing_reference_close'};break
            link=lb['ref']/close
            if not math.isclose(link,1.,abs_tol=1e-12,rel_tol=1e-12):changes+=1
            factor*=link
        vals=tuple(None if b[k] is None else b[k]*factor for k in ('o','h','l','c'))
        if not math.isfinite(factor) or factor<=0 or not all(x is None or math.isfinite(x) and x>0 for x in vals):
            reason={'date':d,'reason':'invalid_price_scale'};break
        adjusted.append(vals); later=(d,b)
    adjusted.reverse()
    return adjusted,changes,reason


def _oscillators(adj,out):
    cs=[r[3] for r in adj]; D=cs[-1]
    for n in MA_WINDOWS:
        if len(cs)>=n:
            ma=math.fsum(cs[-n:])/n;out[f'ma{n}']=ma;out[f'bias{n}']=D/ma-1
    # Standard EMA recursion initialized at the first available close. For reproducible
    # values use the same complete prefix. DIF released at 26, DEA and 2*(DIF-DEA) at 34.
    fast=slow=cs[0];dea=0.;dif=0.
    for c in cs[1:]:
        fast+=(2/13)*(c-fast);slow+=(2/27)*(c-slow);dif=fast-slow;dea+=.2*(dif-dea)
    if len(cs)>=26:out['macd_dif_pct']=dif/D
    if len(cs)>=34:out.update(macd_dea_pct=dea/D,macd_hist_pct=2*(dif-dea)/D)
    start=len(adj)
    while start and adj[start-1][1] is not None and adj[start-1][2] is not None:start-=1
    kk=adj[start:];out['kdj_bars']=len(kk)
    # 9-bar RSV. Flat 9-bar range uses last defined RSV (neutral 50 before the first).
    # K,D start at 50 prior to the first complete window. SMA(x,3,1) = (2*y+x)/3.
    if len(kk)>=9:
        k=kd=rsv=50.
        for i in range(8,len(kk)):
            window=kk[i-8:i+1];h=max(v[1] for v in window);l=min(v[2] for v in window)
            if h>l:rsv=100*(kk[i][3]-l)/(h-l)
            k=(2*k+rsv)/3;kd=(2*kd+k)/3
        out.update(kdj_k=k,kdj_d=kd,kdj_j=3*k-2*kd)


def compute_dclose(rows, signal_date, *, ts_code=None, pool_vol=None, pool_amount=None, sessions=None):
    """Return flat indicator dictionary. Missing data/insufficient windows return None.

    sessions may be an iterable of official open dates covering the supplied prefix. If
    given, an absent date in that calendar is an unknown data gap and older bars are not
    joined across it (conservative for an unreported suspension). A reported zero-volume
    suspension is skipped. Without an explicit calendar, rows are assumed to be the stock's
    consecutive available trading observations, so omitted exchange dates cannot be audited.
    One code per call unless ts_code filters a multi-stock file. Duplicate issuer/day rejects.
    large_order_net_volume is populated only by an explicitly supplied column of that exact
    name and units. Standard daily.csv does not include it and no proxy is substituted.
    """
    D=_date(signal_date); code=None if ts_code is None else str(ts_code).strip().upper(); daymap={};codes=set()
    for r in rows:
        dt=_date(r['trade_date'] if 'trade_date' in r else r['date'])
        if dt>D: continue
        raw_code=r.get('ts_code',r.get('\ufeffts_code'));c=None if raw_code is None else str(raw_code).strip().upper() or None
        if code is not None and c!=code:continue
        codes.add(c)
        if len(codes)>1:raise ValueError('multiple stock codes; specify ts_code or pass only one issuer')
        if dt in daymap:raise ValueError(f'duplicate bar {c} {dt}')
        daymap[dt]=_bar(r)
    out=_blank(D,code if code is not None else next(iter(codes),None))
    if D not in daymap:return out
    latest=daymap[D]
    for dst,src in (('open','o'),('high','h'),('low','l'),('close','c'),('pre_close','ref'),('vol','vol'),('amount','amount'),('large_order_net_volume','large_order_net_volume')):
        out[dst]=latest[src]
    if latest['vol']==0:out['status']='nontrading_signal_bar';return out
    if sessions is not None:
        cal={_date(x) for x in sessions}; ordered=sorted(daymap)
        if not set(ordered)<=cal:raise ValueError('observed trade date absent from supplied exchange calendar')
        # Only gaps between the first supplied observation and D can sever a prefix.
        gap=max((dt for dt in cal if ordered[0]<dt<D and dt not in daymap),default=None)
    else:gap=None
    out['calendar_break_after']=gap
    bars=[(dt,daymap[dt]) for dt in sorted(daymap) if (gap is None or dt>gap) and daymap[dt]['vol']!=0]
    out['history_bars']=len(bars)
    for fld,base in (('vol',pool_vol),('amount',pool_amount)):
        current=latest[fld];out[fld+'_share']=_share(current,base)
        for n in FLOW_WINDOWS:
            if len(bars)>n and current is not None:
                prior=[b[fld] for _,b in bars[-n-1:-1]]
                if all(v is not None for v in prior):
                    denom=math.fsum(prior)/n
                    if denom>0:out[f'{fld}_ratio{n}']=current/denom
    adj,changes,reason=_adjusted(bars);out.update(price_bars=len(adj),price_adjustments=changes,price_break=reason,
                                                status='ok' if adj else 'invalid_signal_price')
    if adj:_oscillators(adj,out)
    return out
