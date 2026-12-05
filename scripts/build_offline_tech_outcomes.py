"""Offline five-year research only. Rebuild strict-U and separate eventual outcomes from local archived quotes.

No network, production input, DC20 environment or brokerage interface. Prices are hypothetical
executions at observed opens. Run python3 -B scripts/build_offline_tech_outcomes.py --help.
"""
import argparse, collections, contextlib, datetime as dt, functools, gzip, hashlib, io, json, math
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
DEFAULT=ROOT/'研究结果'/'DC30五年离线技术版-20261204'
ARCHIVE=ROOT/'研究结果'/'DC30首板-20261204'
FEE=.0045
EPS=1e-7
def check(x,msg):
    if not x:raise ValueError(str(msg))
def sha(b):return hashlib.sha256(b).hexdigest()
def rows(p):
    with (gzip.open(p,'rt',encoding='utf8') if str(p).endswith('.gz') else open(p,encoding='utf8')) as f:return [json.loads(l) for l in f if l.strip()]
def bykey(rs):
    out={(r['date'],r['ts_code']):r for r in rs}
    check(len(out)==len(rs),'nonunique event key');return out
def positive(x):return isinstance(x,(int,float)) and math.isfinite(x) and x>0
def eq(a,b):return a is not None and b is not None and abs(a-b)<EPS
def between(x,lo,hi):return positive(x) and positive(lo) and positive(hi) and lo-EPS<=x<=hi+EPS
def iso(d):return f'{d[:4]}-{d[4:6]}-{d[6:]}'
def grid(d,orig):
    for x in list(range(601 if orig else 571,691))+list(range(781,901)):
        yield f'{iso(d)} {x//60:02}:{x%60:02}:00'
def run(a):
    records=bykey(rows(a.ledger))
    events=bykey([r for r in rows(a.events) if r['prev_class'] in ('OPEN_NORMAL','TRADING_NO_LIMIT')])
    check(events.keys()==records.keys(),'ledger vs frozen first-board keys')
    if a.input:
        native=bykey(rows(a.input));check(native.keys()==records.keys(),'native model universe mismatch')
        for k,r in records.items():
            v=native[k];check(all(r.get(n)==v.get(n) for n in ('T','U','status','entry_price','exit_date','net_return')),('native ledger',k))
    hashes={}
    def raw(p):
        b=p.read_bytes();hashes[str(p)]=sha(b);return json.loads(gzip.decompress(b) if p.suffix=='.gz' else b)
    dates=raw(a.market/'cal.json');ix={d:j for j,d in enumerate(dates)};prevlast=ix[a.asof]
    evidence=raw(a.market/'suspend_evidence.json')
    @functools.lru_cache(18)
    def day(kind,d):
        z=raw(a.market/kind/(d+'.json.gz'));rs=z if isinstance(z,list) else z['rows']
        m={r['ts_code']:r for r in rs};check(len(m)==len(rs) and all(r['trade_date']==d for r in rs),('daily keys',kind,d))
        return m
    @functools.lru_cache(6)
    def mins(d):
        z=raw(a.exec_dir/'minutes'/(d+'.json.gz'));m={r['ts_code']:r for r in z['rows']}
        check(z['date']==d and len(m)==len(z['rows']) and all(r['trade_time']==iso(d)+' 10:01:00' for r in m.values()),('bad minutes',d))
        return set(z['requested']),m
    def trade_at(b,c,stamp,session,lim):
        if b is None:return None
        check(b['ts_code']==c and b['trade_time']==stamp,('minute key',b,stamp))
        v=b.get('vol');check(v is not None and math.isfinite(v) and v>=0,('minute vol',b))
        if not v:return False
        p=b.get('open');check(between(p,session['low'],session['high']) and between(p,lim['down_limit'],lim['up_limit']),('bad minute quote',b,session,lim))
        return p if p>lim['down_limit']+EPS else False
    def get_price(d,c,orig,session,lim):
        # A daily high sitting on the limit proves a full-day lock without a minute assumption.
        full_lock=eq(session['high'],lim.get('down_limit'))
        if orig:
            requested,quotes=mins(d);check(c in requested,('minute not requested',d,c));m=quotes.get(c)
            v=trade_at(m,c,iso(d)+' 10:01:00',session,lim)
            if v:return (v,iso(d)+' 10:01:00','TRADED')
        if full_lock:return None,None,'WHOLE_DAY_LIMIT_DOWN'
        fx=a.exec_dir/'extra'/f'{d}_{int(orig)}_{c}.json.gz'
        if not fx.exists():return None,None,'MISSING_MINUTE'
        rs=raw(fx);m={b['trade_time']:b for b in rs};check(len(m)==len(rs),('extra duplicate',d,c))
        for ts in grid(d,orig):
            v=trade_at(m.get(ts),c,ts,session,lim)
            if v is None:return None,None,'MISSING_MINUTE'
            if v:return v,ts,'TRADED'
        return None,None,'NO_ELIGIBLE_MINUTE'
    statuses=collections.Counter();prior=collections.Counter();cross=collections.Counter();prom=collections.Counter()
    counts=collections.Counter();years=collections.defaultdict(collections.Counter)
    out=a.out;out.mkdir(parents=True,exist_ok=True);file=out/'outcomes.jsonl.gz'
    with contextlib.ExitStack() as stack:
        dest=stack.enter_context(file.open('wb'));gz=stack.enter_context(gzip.GzipFile(filename='',fileobj=dest,mode='wb',mtime=0));w=stack.enter_context(io.TextIOWrapper(gz,encoding='utf8',newline='\n'))
        for (d,c),old in sorted(records.items()):
            ev=events[d,c];i=ix[d];T,U=dates[i+1:i+3];check((T,U)==(old['T'],old['U']) and ev['next_date']==T,('calendar',d,c))
            o=dict(filled=None,T=T,U=U,status='T_DATE_UNKNOWN',slot_return=None,net_return=None,gross_return=None,known_date=None,entry_price=None,exit_price=None,exit_date=None,exit_time=None,filled_bar_end=None,reference_multiplier=None)
            result=dict(date=d,ts_code=c,outcome=o,promoted=None,promotion_known_date=None,aux_net=None,aux_known_date=None,eventual_slot_return=None,eventual_known_date=None,eventual_exit_date=None,eventual_exit_price=None,eventual_exit_time=None,legacy_status=old['status'])
            if T<=a.asof:
                t=day('daily',T).get(c);l=day('stk_limit',T).get(c) or {}
                if not t or not positive(t.get('vol')):
                    s=evidence.get(T+':'+c,[]);confirmed=any(v.get('trade_date')==T and v.get('ts_code')==c and v.get('suspend_type')=='S' and not v.get('suspend_timing') for v in s)
                    if confirmed:
                        check(old['status']=='T_SUSPENDED',('suspend',d,c));o.update(filled=False,status='T_CONFIRMED_SUSPENSION',slot_return=0.,known_date=T)
                    else:o['status']='T_DAILY_UNKNOWN'
                else:
                    op=t['open'];check(between(op,t['low'],t['high']) and between(op,l.get('down_limit'),l.get('up_limit')),('T open',d,c))
                    result['promoted']=int(eq(t['close'],l['up_limit']));result['promotion_known_date']=T
                    check(result['promoted']==(ev['outcome']=='LIMIT_UP'),('promotion',d,c))
                    if eq(op,l['up_limit']):
                        check(old['status'] in ('T_ONE_PRICE_UP','T_OPEN_LIMIT_BROKE'),('locked',d,c));o.update(filled=False,status='T_OPEN_LIMIT_UP',slot_return=0.,known_date=T)
                    else:
                        check(eq(op,old['entry_price']),('entry mismatch',d,c));o.update(filled=True,entry_price=op,status='U_DATE_UNKNOWN')
                        # Carry a notional share/wealth multiplier across archive trading sessions.
                        prev_close=t['close'];mult=1.;reason='U_DATE_UNKNOWN'
                        for j in range(i+2,prevlast+1):
                            sid=dates[j];orig=(sid==U);ss=day('daily',sid).get(c);ll=day('stk_limit',sid).get(c) or {}
                            if not ss or not positive(ss.get('vol')):
                                if orig:reason='U_TRADE_UNKNOWN_OR_SUSPENDED'
                                # Eventual only: independently require later archived fill date. A missing
                                # daily row is NOT itself proof of a suspension; fence unverifiable paths.
                                if not any(e.get('suspend_type')=='S' and not e.get('suspend_timing') for e in evidence.get(sid+':'+c,[])):
                                    div=old.get('missed_daily_sessions',[])
                                    check(sid in div,('unverified delayed path',d,c,sid))
                                    result.setdefault('eventual_unverified_session_dates',[]).append(sid)
                                continue
                            ref=ss['pre_close'];check(positive(ref) and positive(prev_close) and positive(ll.get('down_limit')) and positive(ll.get('up_limit')),('reference',d,c,sid))
                            mult*=prev_close/ref
                            if orig and between(ss['open'],ss['low'],ss['high']) and between(ss['open'],ll['down_limit'],ll['up_limit']) and ss['open']>ll['down_limit']+EPS:
                                result.update(aux_net=ss['open']*mult/op-1-FEE,aux_known_date=U)
                            px,end,why=get_price(sid,c,orig,ss,ll)
                            if orig:reason={'WHOLE_DAY_LIMIT_DOWN':'U_WHOLE_DAY_LIMIT_DOWN','NO_ELIGIBLE_MINUTE':'U_NO_VERIFIED_EXIT_THROUGH_CLOSE','MISSING_MINUTE':'U_MINUTE_GAP','TRADED':'CLOSED'}[why]
                            if why=='MISSING_MINUTE':break
                            if px is not None:
                                gr=px*mult/op-1;net=gr-FEE
                                check(old['status']=='CLOSED' and old['exit_date']==sid and old['filled_bar_end']==end and eq(old['exit_price'],px) and eq(old['net_return'],net) and eq(old['gross_return'],gr),('raw replay vs old',d,c,sid,why))
                                result.update(eventual_slot_return=net,eventual_known_date=sid,eventual_exit_date=sid,eventual_exit_price=px,eventual_exit_time=end[11:])
                                if orig:o.update(status='CLOSED',slot_return=net,net_return=net,gross_return=gr,known_date=U,exit_date=U,exit_time=end[11:],filled_bar_end=end,exit_price=px,reference_multiplier=mult)
                                break
                            prev_close=ss['close']
                        if o['status']!='CLOSED':o['status']=reason
                if o['filled'] is False:result.update(eventual_slot_return=0.,eventual_known_date=T)
            if old['status']=='CLOSED':
                check(result['eventual_exit_date']==old['exit_date'] and eq(result['eventual_slot_return'],old['net_return']),('eventual',d,c))
            check(o['known_date'] is None or o['known_date']<=a.asof,('asof',d,c))
            check(result['promotion_known_date'] is None or result['promotion_known_date']<=a.asof,('prom date',d,c))
            statuses[o['status']]+=1;prior[old['status']]+=1;prom[str(result['promoted'])]+=1
            years[d[:4]][o['status']]+=1
            for k,v in [('total',True),('bought',o['filled'] is True),('confirmed_nonfill',o['filled'] is False),('strict_slot_known',o['slot_return'] is not None),('strict_bought_closed',o['status']=='CLOSED'),('entry_unknown',o['filled'] is None),('aux_bought_known',result['aux_net'] is not None),('eventual_known',result['eventual_slot_return'] is not None),('eventual_bought_closed',result['eventual_exit_date'] is not None),('primary_same_day_delayed_minute',o['filled_bar_end'] and o['exit_time']!='10:01:00'),('primary_ref_adjusted',o['status']=='CLOSED' and not eq(o['reference_multiplier'],1.)),('eventual_delayed_session',result['eventual_exit_date'] and result['eventual_exit_date']>U),('eventual_unverified_session_paths',bool(result.get('eventual_unverified_session_dates')))]:counts[k]+=int(bool(v))
            if result['eventual_exit_date'] and result['eventual_exit_date']>U:cross[o['status']]+=1
            w.write(json.dumps(result,separators=(',',':'),allow_nan=False)+'\n')
    seed={str(p):sha(p.read_bytes()) for p in [a.ledger,a.events]+([a.input] if a.input else [])}
    h=hashlib.sha256()
    for n,s in sorted(hashes.items()):
        # Dataset root locations can change; filename and source family distinguish objects.
        rel=n.replace(str(a.market),'MARKET').replace(str(a.exec_dir),'EXEC')
        h.update((rel+' '+s+'\n').encode())
    audit=dict(asof=a.asof,first_D=min(events)[0],last_D=max(events)[0],signal_dates=len({k[0] for k in events}),
               counts=dict(counts),primary_status=dict(statuses),legacy_status=dict(prior),promotion_counts=dict(prom),strict_reasons_for_eventual_delay=dict(cross),annual_primary={k:dict(v) for k,v in years.items()},
               source='Separately authorized offline research from previously archived data only; not a production input or single-upstream backtest; no external API calls.',
               source_checks=dict(ledger_and_universe_sha256=seed,raw_files_rehashed=len(hashes),raw_dataset_fingerprint=h.hexdigest(),raw_source_locations=[str(a.market),str(a.exec_dir)],frozen_prices='Archived 1-min end timestamp, OPEN, VOLUME; no raw minute H/L available to verify within-bar extrema. Verified the minute price against the session OHLC/limits and exact code/timestamp. Supplemental rows must be contiguous from 10:01; full-day sealed can be proven from daily high equals down_limit.'),
               contract=dict(primary='T positive-volume daily open below upper limit; confirmed full suspension/at-upper open zero, no stock substitution; U-only first eligible minute open strictly above floor from 10:01 end stamp. U suspension/block/unknown stays unknown. Separate eventual labels allow later sessions, starting at 09:31 end stamp. Never use eventual or auxiliary fields as main targets.',
                             labels='Promotion known on T close, zero for actually traded stock not at upper limit. Nonfills known on T, strict net known on U, aux net known on U, eventual net only on its actual exit date. Dates are market observation dates, not original vendor archive publication timestamps.',
                             wealth='Prior actual close divided by each next daily reference close; round-trip 0.0045 of entry notional subtracted once. Aux (bought only) is U actual open strictly above floor, no lag. No costs on no trade.',
                             selection='Exact same pre-frozen 49,875 primary-universe keys as independent project trade archive. Previous trading day with volume and not limit-closed (including verified no-limit IPO days). Source 2026 single-source universe may differ in dates and coverage.',
                             eventual_path='If a later-sale path includes a daily row absence without an explicit archived suspension record, keep its verified actual later price and identify those dates; do not interpret those paths as proving the impossibility of an earlier sale.'),
               outcomes_sha256=sha(file.read_bytes()))
    (out/'outcome-audit.json').write_text(json.dumps(audit,ensure_ascii=False,indent=2)+'\n',encoding='utf8');return audit
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--market',type=Path,default=Path('/tmp/a5limit'));p.add_argument('--exec-dir',type=Path,default=Path('/tmp/dc30firstboard/exec'));p.add_argument('--ledger',type=Path,default=ARCHIVE/'模拟交易.jsonl.gz');p.add_argument('--events',type=Path,default=ARCHIVE/'首板标签.jsonl.gz');p.add_argument('--input',type=Path,default=Path('/tmp/dc30_native/input.jsonl.gz'));p.add_argument('--asof',default='20261204');p.add_argument('--out',type=Path,default=DEFAULT);a=p.parse_args();print(json.dumps(run(a)['counts']))
