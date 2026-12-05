"""Offline-only D-close rebuild for an expressly authorized historical research copy. No network or DC20 dependency."""
import argparse
from collections import Counter,defaultdict,deque
import csv
import gzip
import hashlib
import io
import json
import math
from pathlib import Path

if __package__:
    from .dclose_technicals import compute_dclose
    from .build_source_rank_panel import make_f, BARS
else:
    from dclose_technicals import compute_dclose
    from build_source_rank_panel import make_f, BARS

ROOT=Path(__file__).resolve().parents[1]
DEFAULT_OUT=ROOT/'研究结果/DC30五年离线技术版-20261204'
BASE=('d_gap','opens','first','last','seal_ratio','turnover','log_amount')
TECH=('vol_ratio5','vol_ratio20','amount_ratio5','amount_ratio20','bias5','bias10','bias20','bias30','bias60','macd_dif_pct','macd_dea_pct','macd_hist_pct','kdj_j')


def number(v):
    try:r=float(v);return r if math.isfinite(r) else None
    except (TypeError,ValueError):return None


def positive(x):
    v=number(x);return v if v is not None and v>0 else None


def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()


def json_rows(path):
    with gzip.open(path,'rt',encoding='utf8') as f:v=json.load(f)
    return v['rows'] if isinstance(v,dict) else v


def csv_rows(p,d):
    if not p.is_file():return {}
    out={}
    opener=gzip.open if p.suffix=='.gz' else open
    with opener(p,'rt',encoding='utf-8-sig',newline='') as f:
        for r in csv.DictReader(f):
            c=r.get('ts_code')
            if r.get('trade_date')==d and c:out[c]=r if c not in out else None
    return out


def eq(x,y,tol=1e-6):
    a=number(x);b=number(y);return a is not None and b is not None and abs(a-b)<=tol


def clone_match(v,r):
    return v and all(eq(v.get(k),r.get(k)) for k in ('open','high','low','close')) and eq(v.get('vol'),r.get('vol'),.011)


def supplemental(part,d,table,provenance,group):
    if part is None:return {}
    paths=[p for p in (part/d/(table+'.csv.gz'),part/d/(table+'.csv')) if p.is_file()]
    if len(paths)>1:raise ValueError('ambiguous supplemental source '+d+' '+table)
    if not paths:return {}
    p=paths[0];provenance[group+'_'+table].add(p)
    return csv_rows(p,d)


def checked_amount(v,r):
    if not v or not clone_match(v,r):return None
    if v.get('pre_close') not in (None,'') and not eq(v.get('pre_close'),r.get('pre_close')):return None
    amt=positive(v.get('amount'));vol=positive(v.get('vol'))
    if not amt or not vol:return None
    # Supplied daily amount is in thousands of CNY and vol in lots of 100.
    # Allow roundoff in vendor-aggregated VWAP but never accept incompatible units.
    vwap=amt*10/vol
    return amt if float(r['low'])-.021<=vwap<=float(r['high'])+.021 else None


def checked_detail(v,row,cap):
    return v if (v and positive(row.get('close')) and positive(cap) and eq(row['close'],cap) and eq(v.get('close'),row['close'])) else {}


def assemble(a):
    sup=getattr(a,'supplement',None);local=getattr(a,'local_supplement',None)
    if (sup or local) and a.out.resolve()==DEFAULT_OUT.resolve():raise ValueError('separate --out required for supplemented research')
    pool=defaultdict(dict)
    with gzip.open(a.pool,'rt',encoding='utf8') as f:
        for line in f:
            r=json.loads(line);d,c=r['date'],r['ts_code']
            if c in pool[d]:raise ValueError('duplicate D candidate')
            pool[d][c]=r.get('name')
    events=set(pool);dates=sorted(events);start,end=dates[0],dates[-1];cal=sorted(d for d in json.loads((a.base/'cal.json').read_text()) if start<=d<=end)
    if dates!=cal:raise ValueError('D roster does not cover base trading calendar')
    warm=sorted(p for p in a.warm.glob('????????.json.gz') if p.name[:8]<start)[-120:]
    if len(warm)<120:raise ValueError('insufficient raw warmup calendar before first D')
    files={p.name[:8]:p for p in warm};files.update({d:a.base/'daily'/f'{d}.json.gz' for d in cal}); all_dates=sorted(files)
    if not set(cal)<=set(p.name[:8] for p in (a.base/'stk_limit').glob('????????.json.gz')):raise ValueError('missing official limit date')
    srcpaths=defaultdict(set);srcpaths['issuer_D_roster'].add(a.pool);srcpaths['calendar'].add(a.base/'cal.json')
    detail=defaultdict(dict)
    for directory in (a.pre_liq,a.liq):
        for p in sorted(directory.glob('????????.json.gz')):
            rows=json_rows(p);used=False
            for r in rows:
                d,c=r['trade_date'],r['ts_code']
                if not all_dates[0]<=d<=end:continue
                # Prefer the main five-year batch in its window. Warmup-only archive overlaps it for a few days.
                if directory==a.pre_liq and d>=start:continue
                if c in detail[d]:raise ValueError('duplicate event detail in stock/date')
                detail[d][c]=r;used=True
            if used:srcpaths['historical_limit_liquidity_batches'].add(p)
    ct=Counter();fc=Counter();yearly=defaultdict(Counter);hist=defaultdict(lambda:deque(maxlen=120));done=set();a.out.mkdir(parents=True,exist_ok=True)
    final=a.out/'features.jsonl.gz';partial=a.out/'features.jsonl.gz.partial'
    with partial.open('wb') as dest,gzip.GzipFile(fileobj=dest,filename='',mode='wb',mtime=0) as gz,io.TextIOWrapper(gz,encoding='utf8') as out:
        for i,d in enumerate(all_dates):
            if i%250==0:print('calendar',i,'/',len(all_dates),d,flush=True)
            rows=json_rows(files[d]);srcpaths['raw_ohlcv'].add(files[d]);is_event=d in pool;vdir=a.vintage/d[:4]/d
            vintage=csv_rows(vdir/'daily.csv',d);basic=csv_rows(vdir/'daily_basic.csv',d) if is_event else {};vdet=csv_rows(vdir/'limit_list_d.csv',d) if is_event else {}
            for n,v in [('daily',vintage),('daily_basic',basic),('limit_list_d',vdet)]:
                if v:srcpaths['upstream_D_vintage_'+n].add(vdir/(n+'.csv'))
            extra=supplemental(sup,d,'daily',srcpaths,'offline_vendor')
            extra_local=supplemental(local,d,'daily',srcpaths,'offline_local')
            xbasic=supplemental(sup,d,'daily_basic',srcpaths,'offline_vendor') if is_event else {}
            xdetail=supplemental(sup,d,'limit_list_d',srcpaths,'offline_vendor') if is_event else {}
            lpath=(a.base/'stk_limit' if is_event else a.warm_limits)/f'{d}.json.gz'
            caps={r['ts_code']:r['up_limit'] for r in json_rows(lpath)} if lpath.is_file() else {}
            if lpath.is_file():srcpaths['exchange_limits'].add(lpath)
            daydetail=detail.get(d,{});candidate={};seen=set()
            for r in rows:
                c=r['ts_code']
                if r.get('trade_date')!=d or c in seen:raise ValueError('misdated / duplicate raw daily bar')
                seen.add(c);dv=vintage.get(c);dt=checked_detail(daydetail.get(c),r,caps.get(c));alt=vdet.get(c)
                if not dt and alt and alt.get('limit_type')=='U':dt=checked_detail(alt,r,caps.get(c))
                amt=positive(r.get('amount'));amt_from='raw_daily' if amt else None
                if amt is None and dv and clone_match(dv,r):
                    amt=positive(dv.get('amount'));amt_from='upstream_D_vintage_daily' if amt else None
                elif amt is None and dv:ct['vintage_OHLCV_mismatch_skipped']+=1
                for arm,lookup in (('offline_vendor_daily',extra),('offline_local_daily',extra_local)):
                    if amt is None and c in lookup:
                        amt=checked_amount(lookup[c],r)
                        if amt is None:ct[arm+'_crosscheck_skipped']+=1
                        else:amt_from=arm
                if amt is None and dt and positive(dt.get('amount')):
                    amt=float(dt['amount'])/1000.;amt_from='confirmed_limit_day_detail_amount_CNY_div_1000'
                ct['history_amount_'+str(amt_from)]+=1
                bar=(d,r.get('open'),r.get('high'),r.get('low'),r.get('close'),r.get('pre_close'),r.get('vol'),amt);hist[c].append(bar)
                if is_event and c in pool[d]:candidate[c]=(dt,amt_from)
            if not is_event:continue
            if candidate.keys()!=pool[d].keys():raise ValueError(f'missing stock OHLC record {d}: {sorted(pool[d].keys()-candidate.keys())[:4]}')
            for c in sorted(candidate):
                dt,source=candidate[c];bars=[dict(zip(BARS,b)) for b in hist[c]]
                # Exactly the source builder's last 120 observed stock bars. An absent exchange
                # session severs the older portion. Only pass session dates covering those bars.
                sessions=all_dates[max(0,i-119):i+1]
                if bars[0]['trade_date']<sessions[0]:bars=[b for b in bars if b['trade_date']>=sessions[0]]
                tk=compute_dclose(bars,d,sessions=sessions);r=bars[-1];ref=positive(r.get('pre_close'))
                if not ref:raise ValueError(f'missing official D previous close for candidate {(d,c)}')
                ff=make_f(r,ref,dt,basic.get(c) or {},tk)
                xe=xdetail.get(c) or {};xe=checked_detail(xe,r,caps.get(c)) if (xe.get('limit_type') or xe.get('limit'))=='U' else {}
                xb=xbasic.get(c) or {}
                if xb.get('close') not in (None,'') and not eq(xb.get('close'),r.get('close')):xb={}
                if xe or xb:
                    fill=make_f(r,ref,xe,xb,tk)
                    for k in ('opens','first','last','seal_ratio','turnover'):
                        if ff[k] is None and fill[k] is not None:
                            ff[k]=fill[k];ct['supplemented_'+k]+=1
                    if ff['first'] is not None and ff['last'] is not None and ff['first']>ff['last']:
                        raise ValueError(f'inconsistent merged event times {(d,c)}')
                outf={k:ff[k] for k in BASE+TECH};found=[k for k,v in outf.items() if v is not None]
                fc.update(found);yearly[d[:4]].update(found);yearly[d[:4]]['records']+=1;ct['candidate_amount_'+str(source)]+=1;ct['candidate_has_confirmed_limit_detail']+=bool(dt);ct['candidate_reference_adjustment_in_window']+=bool(tk['price_adjustments']);ct['candidate_bars_lt60']+=tk['price_bars']<60
                record={'date':d,'ts_code':c,'name':pool[d][c],'f':outf,'volume_price_bars':tk['price_bars'],'amount_source':source,'large_order_net_volume':None}
                out.write(json.dumps(record,ensure_ascii=False,separators=(',',':'),allow_nan=False)+'\n');done.add((d,c))
    if len(done)!=sum(map(len,pool.values())):raise ValueError('pool output mismatch')
    sal={}
    for k,ps in srcpaths.items():
        comp=hashlib.sha256();ss=sorted(ps)
        for p in ss:
            comp.update((str(p)+'\t'+sha(p)+'\n').encode())
        sal[k]={'files':len(ss),'first':str(ss[0]),'last':str(ss[-1]),'ordered_path_tab_file_sha256_digest':comp.hexdigest()}
    audit=dict(status='offline_research_only',scope='User approved existing historic raw quotes solely for this local backtest. This is not a single-upstream production / formal shadow artifact.',
        first_D=start,last_D=end,D_days=len(dates),records=len(done),raw_warmup=[all_dates[0],warm[-1].name[:8]],warmup_days=len(warm),fields=list(BASE+TECH),
        nonnull_by_field={k:fc[k] for k in BASE+TECH},nonnull_by_year={y:dict(c) for y,c in sorted(yearly.items())},
        sources=sal,pool_sha256=sha(a.pool),sha256=sha(partial),audit_counts=dict(ct),
        rules=['Fixed prior research D/date/code/name roster; labels/features from its frozen dataset were never used for computing features.',
               'Base seven fields and thirteen technical features are generated with the source-only make_f and compute_dclose functions. Warmup uses 120 prior raw exchange sessions, no D+1 or other future information. Missing raw stock sessions truncate history. Price scales follow each subsequent observed pre_close and stop at unknown links.',
               'Historical daily raw cache has OHLC, pre_close and vol but no amount. Verified upstream as-of-D daily amount, reported in thousands of CNY, is used when date/issuer/OHLC and volume match. Otherwise only proven limit-up day amounts may be used, in CNY divided by 1000. Relative amount requires each of the 5/20 immediately prior observations. No close*volume or interpolation.',
               'D vintage daily_basic turnover preferred if supplied, otherwise use that exact stock and date limit-list turnover. Historical confirmed event seal/count/times use recorded rows matching D close and actual upper limit. Missing source fields remain null.',
               'Other than these time-stamped upstream vintage daily.csv and event-day details, no full five-year market-wide daily amount archive verified in the examined local research caches. Historic raw data may include corrections; cannot establish the exact originally published D bytes for all years.',
               'No return labels, no ranking, no broker order and no market-data download were produced.'])
    if sup or local:
        audit['scope']='Explicitly authorized local-only five-year research with retrospective history supplements. No production inputs or predictions are updated.'
        audit['rules'][2:]=['Daily amount precedence: raw bar, matching upstream vintage, verified offline vendor then verified local daily supplement (thousands CNY), verified limit-day amount (CNY/1000). Rolling amounts require continuous complete lookback. No synthetic amount.',
            'Retain original event features; only fill missing event fields from verified date/code U-limit records matching official D cap and close, or matching daily_basic turnover. Unavailable history stays null.',
            'Historical raw re-fetches may contain corrections. Original as-of publication bytes cannot be guaranteed for the full archive. No labels used to reconstruct features.']
    partial.replace(final);(a.out/'coverage.json').write_text(json.dumps(audit,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf8');print('COMPLETE',len(done),audit['nonnull_by_field'],flush=True)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    args={'pool':ROOT/'研究结果/DC30原生首板样本-20261204/D日特征.jsonl.gz','base':Path('/private/tmp/a5limit'),'warm':Path('/private/tmp/dc30ridge/market/warm_ohlc'),'warm_limits':Path('/private/tmp/dc30ridge/market/warm_limit'),'pre_liq':Path('/private/tmp/dc30_rank5/pre/liquidity'),'liq':Path('/private/tmp/dc30ridge/liquidity'),'vintage':Path('/private/tmp/dc30-20view-vintage/data/raw'),'out':DEFAULT_OUT}
    for k,v in args.items():p.add_argument('--'+k.replace('_','-'),type=Path,default=v)
    for k in ('supplement','local-supplement'):p.add_argument('--'+k,type=Path,default=None)
    assemble(p.parse_args())

if __name__=='__main__':main()
