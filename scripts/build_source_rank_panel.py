"""Build a point-in-time first-board panel from one locally extracted upstream repository.

All f and tech fields use only D and its historical prefix. Market-open outcomes and
the separate next-open auxiliary target carry their own maturation dates.
"""
import argparse
import collections
import contextlib
import io
import csv
import datetime
import gzip
import hashlib
import json
import math
import re
from pathlib import Path

try:
    from .dclose_technicals import compute_dclose
    from .source_rank_outcome import CURRENT_EXIT_CLOCK, DATED_POLICY, EXIT_POLICIES, first_bar_end, label_day, _calendar, _next, _raw, _dir, _daily_file, reference, cents, matched_limit_pair
except ImportError:
    from dclose_technicals import compute_dclose
    from source_rank_outcome import CURRENT_EXIT_CLOCK, DATED_POLICY, EXIT_POLICIES, first_bar_end, label_day, _calendar, _next, _raw, _dir, _daily_file, reference, cents, matched_limit_pair

TECH_KEYS = ('vol_ratio5','vol_ratio20','amount_ratio5','amount_ratio20','bias5','bias10','bias20','bias30','bias60','macd_dif_pct','macd_dea_pct','macd_hist_pct','kdj_k','kdj_d','kdj_j','large_order_net_volume')
BARS=('trade_date','open','high','low','close','pre_close','vol','amount')
MAIN_CODE=re.compile(r'^(?:60[0-9]{4}\.SH|00[0-9]{4}\.SZ)$')
ST=re.compile(r'^(?:S\*ST|SST|\*ST|ST)')
CENT=1e-7
def num(x):
    try:
        v=float(x)
        return v if math.isfinite(v) else None
    except (TypeError,ValueError):return None

def pos(x):
    v=num(x)
    return v if v is not None and v>0 else None

def normal_limits(ref,lim):
    return matched_limit_pair(ref,lim,percentages=(10,))

def regular_name(name):
    name=(name or '').strip().upper()
    for p in ('XD','XR','DR'):
        if name.startswith(p):name=name[len(p):]
    return bool(name) and not ST.match(name) and not name.startswith('退市') and not name.endswith('退')

def clock(value):
    s=str(value or '').replace(':','').strip()
    if s.endswith('.0'):s=s[:-2]
    if not s.isdigit() or len(s) not in (5,6):return None
    s=s.zfill(6);h,m,sec=int(s[:2]),int(s[2:4]),int(s[4:])
    if not ('092500'<=s<='113000' or '130000'<=s<='150000') or m>=60 or sec>=60:return None
    return h*60+m-570+sec/60

def dayfile(root,d,f):
    return _daily_file(_dir(root,d)/f,d) if d else {}

def basic(root,d):
    p=_dir(root,d)/'stock_basic.csv'
    if not p.exists():return {}
    out={}
    with p.open(encoding='utf-8-sig',newline='') as f:
        for r in csv.DictReader(f):
            c=r.get('ts_code')
            if c:out[c]=None if c in out else r
    return out

def ipo_state(listing,d,dates):
    if not listing or not re.fullmatch(r'\d{8}',listing) or listing>d:return 'unknown'
    if listing<'20230410':return 'seasoned'  # stocks listed before the 2023 main-board IPO regime
    if sum(listing<=a<=d for a in dates)>=6:return 'seasoned'
    if listing in dates:
        observed=[a for a in dates if listing<=a<=d]
        # If a weekday is missing, the "first five sessions" cannot be proven.
        if all(_next(observed,a,False)==b for a,b in zip(observed,observed[1:])):return 'unlimited'
    return 'unknown'

def valid_bar(r):
    if not r or not pos(r.get('vol')):return False
    h,l,o,c=[pos(r.get(k)) for k in ('high','low','open','close')]
    return all(v is not None for v in (h,l,o,c)) and l<=min(o,c)<=max(o,c)<=h

def prior_class(c,listing,prev,pr,p_lim,dates):
    if not prev or not valid_bar(pr):return 'unknown'
    if ipo_state(listing,prev,dates)=='unlimited':return 'open'
    cap=pos((p_lim or {}).get('up_limit'))
    if not cap:return 'unknown'
    high=pos(pr.get('high'));close=pos(pr.get('close'))
    if high>cap+CENT:return 'unknown'
    return 'closed' if abs(close-cap)<CENT else 'open'

def follow(root,code,T,U,o):
    # Promotion and auxiliary labels are independently observable. U open may
    # be seen without any U minute quote; it must never replace the main target.
    out=dict(promoted=None,promotion_known_date=None,aux_net=None,aux_known_date=None,u_closed_at_limit=None,u_limit_known_date=None)
    if not T:return out
    t=dayfile(root,T,'daily.csv').get(code) or {}
    lim=dayfile(root,T,'stk_limit.csv').get(code) or {}
    upper=pos(lim.get('up_limit')); lower=pos(lim.get('down_limit'))
    if valid_bar(t) and upper and lower and 0<lower<upper and float(t['high'])<=upper+CENT and float(t['low'])>=lower-CENT:
        out.update(promoted=int(abs(float(t['close'])-upper)<CENT),promotion_known_date=T)
    if not U:return out
    u=dayfile(root,U,'daily.csv').get(code) or {};ul=dayfile(root,U,'stk_limit.csv').get(code) or {}
    hi=pos(ul.get('up_limit'));lo=pos(ul.get('down_limit'));ref,source=reference(u)
    if not(valid_bar(u) and hi and lo and hi>lo):return out
    if float(u['high'])<=hi+CENT and float(u['low'])>=lo-CENT:
        out.update(u_closed_at_limit=int(abs(float(u['close'])-hi)<CENT),u_limit_known_date=U)
    if o.get('filled') is not True or not valid_bar(t) or not ref:return out
    if source=='inferred_verified' and not matched_limit_pair(ref,ul):return out
    sell=float(u['open'])
    if not (lo+CENT<sell<=hi+CENT) or float(u['high'])>hi+CENT or float(u['low'])<lo-CENT:return out
    out.update(aux_net=sell*float(t['close'])/(ref*o['entry_price'])-1-.0045,aux_known_date=U)
    return out

def make_f(r,ref,limitrow,base,tech):
    amt=pos(r.get('amount')); amount_yuan=amt*1000 if amt else None
    # daily.amount is THOUSAND CNY. limit_list_d.amount and fd_amount are CNY.
    detail_amount=pos(limitrow.get('amount'))
    seal=num(limitrow.get('fd_amount'))
    if seal is None:seal=num(limitrow.get('seal_amount'))
    denom=detail_amount or amount_yuan
    first,last=clock(limitrow.get('first_time')),clock(limitrow.get('last_time'))
    if first is not None and last is not None and first>last:first=last=None
    opens=num(limitrow.get('open_times'));turn=num(base.get('turnover_rate'))
    if turn is None:turn=num(limitrow.get('turnover_ratio'))
    f=dict(d_gap=float(r['open'])/ref-1,opens=opens if opens is not None and opens>=0 and opens.is_integer() else None,
           first=first,last=last,seal_ratio=seal/denom if seal is not None and seal>=0 and denom else None,
           turnover=turn/100 if turn is not None and turn>=0 else None,log_amount=math.log1p(amount_yuan) if amount_yuan else None)
    f.update({k:tech.get(k) for k in TECH_KEYS})
    return f

def build_panel(root,out,audit,*,start=None,end=None,exit_clock=CURRENT_EXIT_CLOCK):
    if exit_clock not in EXIT_POLICIES:raise ValueError('unknown DC30 exit policy')
    root=_raw(root);out=Path(out);audit=Path(audit)
    if root.name!='raw' and not any(root.glob('????/????????/daily.csv')):raise ValueError('expected repository or data/raw')
    dates=_calendar(root)
    if not dates:raise ValueError('no dated source folders')
    if end is None:end=dates[-1]
    hist=collections.defaultdict(lambda:collections.deque(maxlen=120));prev=None;pday={};plimits={}
    allstats=collections.Counter();feature_n=collections.Counter();status=collections.Counter();per={}; breakdates=[]
    u_bias=collections.defaultdict(collections.Counter)
    days_since_break=[];out.parent.mkdir(parents=True,exist_ok=True);audit.parent.mkdir(parents=True,exist_ok=True)
    with contextlib.ExitStack() as stack:
        if str(out).endswith('.gz'):
            stream=stack.enter_context(out.open('wb'))
            zipped=stack.enter_context(gzip.GzipFile(filename='',fileobj=stream,mode='wb',mtime=0))
            w=stack.enter_context(io.TextIOWrapper(zipped,encoding='utf-8',newline='\n'))
        else:
            w=stack.enter_context(out.open('w',encoding='utf8',newline='\n'))
        for i,d in enumerate(dates):
            if d>end:break
            adj=bool(prev and _next(dates,prev,False)==d);q=collections.Counter();unresolved=[]
            if not adj:
                hist.clear();days_since_break=[]
                if prev:breakdates.append([prev,d])
            days_since_break.append(d)
            prices=dayfile(root,d,'daily.csv'); limits=dayfile(root,d,'stk_limit.csv'); equities=basic(root,d)
            detail=dayfile(root,d,'limit_list_d.csv'); db=dayfile(root,d,'daily_basic.csv')
            picks={};eligible=dict();refs={}
            for c,r in prices.items():
                if not MAIN_CODE.match(c) or not r:continue
                ref,rs=reference(r);refs[c]=ref;q['ref_'+rs]+=1
                # Keep compact fixed-size history per issuer, no repeated market-wide
                # scans. Missing issuer/day is detected by compute_dclose(sessions).
                row=(d,num(r.get('open')),num(r.get('high')),num(r.get('low')),num(r.get('close')),ref,num(r.get('vol')),num(r.get('amount')))
                hist[c].append(row)
                if not valid_bar(r) or abs(float(r['high'])-float(r['close']))>CENT:continue
                li=limits.get(c) or {};cap=pos(li.get('up_limit'));e=equities.get(c) or {}
                if cap and abs(float(r['close'])-cap)>CENT:continue
                # Disregard obvious non-limit closes with a verified reference.
                if ref and cents(r['close'])!=(cents(ref)*110+50)//100:continue
                if not cap or not ref or not pos(li.get('down_limit')):
                    unresolved.append([c,'D_LIMIT_OR_REFERENCE_UNKNOWN']);continue
                if not normal_limits(ref,li) or float(r['low'])<float(li['down_limit'])-CENT:continue
                if not e.get('market') or not e.get('name'):
                    unresolved.append([c,'D_MARKET_OR_NAME_UNKNOWN']);continue
                if e['market']!='主板' or not regular_name(e['name']):continue
                ipo=ipo_state(e.get('list_date'),d,dates)
                if ipo=='unknown':
                    unresolved.append([c,'D_IPO_AGE_UNKNOWN']);continue
                if ipo!='seasoned':continue
                if not adj:q['D_HIT_WITHOUT_ADJACENT_PREV']+=1;continue
                pc=prior_class(c,e['list_date'],prev,pday.get(c),plimits.get(c),dates)
                if pc=='unknown':unresolved.append([c,'PREV_TRADE_OR_LIMIT_UNKNOWN']);continue
                if pc=='closed':continue
                picks[c]=e;r_l=detail.get(c) or {}
                if r_l.get('limit_type')!='U' or (r_l.get('close') and cents(r_l['close'])!=cents(r['close'])):r_l={}
                eligible[c]=r_l
            emit=(not start or d>=start)
            if emit:
                outcomes=label_day(root,d,sorted(picks),calendar=dates,exit_clock=exit_clock)
                required=bool(prices and limits and equities and adj and pday and plimits)
                share_known=required and not unresolved
                vol_total=sum(pos(prices[c].get('vol')) or 0 for c in picks) if share_known else None
                amt_total=(sum(pos(prices[c].get('amount')) or 0 for c in picks)
                           if share_known and all(pos(prices[c].get('amount')) for c in picks) else None)
                for c,e in sorted(picks.items()):
                    bars=hist[c];raws=[dict(zip(BARS,b)) for b in bars]
                    for b in raws:b['ts_code']=c
                    tech=compute_dclose(raws,d,ts_code=c,pool_vol=vol_total,pool_amount=amt_total,sessions=days_since_break)
                    f=make_f(prices[c],refs[c],eligible[c],db.get(c) or {},tech)
                    o=outcomes[c];extra=follow(root,c,o['T'],o['U'],o)
                    rec=dict(date=d,ts_code=c,name=e['name'],f=f,tech=tech,outcome=o,**extra)
                    w.write(json.dumps(rec,ensure_ascii=False,separators=(',',':'),allow_nan=False)+'\n')
                    q['candidates']+=1
                    if not eligible[c]:q['absent_from_confirming_limit_list']+=1
                    if extra['promoted'] is not None:q['promotion_known']+=1
                    if extra['aux_net'] is not None:q['aux_known']+=1
                    if o['slot_return'] is not None:q['slot_known']+=1
                    status[o['status']]+=1
                    groups=['all_confirmed_D_candidates']
                    if o.get('filled') is True:
                        groups+=['confirmed_T_buys', ('verified_'+o['planned_exit_clock'].replace(':','')+'_exits') if o['status']=='CLOSED' else 'T_bought_but_exit_unknown']
                    elif o.get('filled') is False:groups+=['confirmed_T_nonfills']
                    else:groups+=['T_fill_unknown']
                    for g in groups:
                        z=u_bias[g];z['all_rows']+=1
                        if extra['u_closed_at_limit'] is None:z['unknown_U_close']+=1
                        else:
                            z['U_close_known']+=1;z['U_close_at_limit']+=extra['u_closed_at_limit']
                    feature_n.update(k for k,v in f.items() if v is not None)
                q['unresolved_candidates']=len(unresolved)
                required=bool(prices and limits and equities and adj and pday and plimits)
                per[d]=dict(counts=dict(q),adjacent_previous=adj,required_files_present=required,
                            pool_complete_under_snapshots=bool(required and not unresolved),
                            unresolved=unresolved,previous_archive_date=prev)
                allstats.update(q)
            pday=prices;plimits=limits;prev=d
    with out.open('rb') as f:digest=hashlib.sha256(f.read()).hexdigest()
    for k in ('d_gap','opens','first','last','seal_ratio','turnover','log_amount')+TECH_KEYS:feature_n.setdefault(k,0)
    for g in u_bias.values():
        for k in ('unknown_U_close','U_close_known','U_close_at_limit'):g.setdefault(k,0)
        g['rate_given_U_known']=g['U_close_at_limit']/g['U_close_known'] if g['U_close_known'] else None
    au=dict(u_close_limit_coverage_bias={g:dict(z) for g,z in u_bias.items()},source='a-share-top3-data only; external market calls disabled',date_count=len(per),
            exit_clock=exit_clock,first_exit_bar_end=first_bar_end(exit_clock) if exit_clock!=DATED_POLICY else None,
            first_date=min(per,default=None),last_date=max(per,default=None),counts=dict(allstats),
            status_counts=dict(status),features_nonnull=dict(feature_n),calendar_boundaries=breakdates,
            complete_source_pool_dates=sum(x['pool_complete_under_snapshots'] for x in per.values()),
            fields=dict(first_last='calendar minutes from 09:30; auction -5 allowed',turnover='fraction',vol='original daily.vol, lots',amount='original daily.amount, thousands of CNY',seal_ratio='CNY / CNY',log_amount='ln(1 + daily.amount * 1000)',large_order_net_volume='unavailable; no tick size/direction or stock-level size-class flow',indicators='up to 120 issuer daily rows; price series linked to signal date through verified reference closes. Unexplained missing market weekdays reset history. EMA needs warmup after a reset.',primary='first_exit_bar_end from outcome: minute open or verified later opportunity; unknown remains null',aux='separate next-open net, never replaces primary'),
            sha256=digest,dates=per)
    manifest=root.parent.parent/'manifest.json'
    if manifest.is_file():
        metadata=json.loads(manifest.read_text(encoding='utf8'))
        au['input_manifest']={'sha256':hashlib.sha256(manifest.read_bytes()).hexdigest(),'repository':metadata.get('upstream'),
                              'head':metadata.get('head'),'algorithm':metadata.get('algorithm'),'time_evidence':metadata.get('time_evidence')}
    audit.write_text(json.dumps(au,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    return au

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',required=True);p.add_argument('--out',required=True)
    p.add_argument('--audit',required=True);p.add_argument('--start');p.add_argument('--end');
    p.add_argument('--exit-clock',choices=EXIT_POLICIES,default=CURRENT_EXIT_CLOCK,
                   help='Fixed current clock for training, by-exit-date for historical ledger rules, or an explicit historical clock for replay.');a=p.parse_args()
    r=build_panel(a.root,a.out,a.audit,start=a.start,end=a.end,exit_clock=a.exit_clock)
    print(json.dumps({k:r[k] for k in ['first_date','last_date','counts','status_counts','complete_source_pool_dates','sha256']},ensure_ascii=False))
if __name__=='__main__':main()
