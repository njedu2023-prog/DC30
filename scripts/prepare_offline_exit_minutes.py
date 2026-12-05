"""Prepare only the DC30 research holdings' dated 1-minute quotes; never used at runtime.
Input rank schedules and archived limits are fixed. Output is retained locally.
A read-only authorized Tushare transport is optional for missing part of this offline research.
"""
import argparse,collections,concurrent.futures,csv,datetime,functools,gzip,hashlib,io,json,math,sys,time
from pathlib import Path
try: from .fetch_offline_daily_supplement import load_adapter,Rate,sanitized
except ImportError: from fetch_offline_daily_supplement import load_adapter,Rate,sanitized

ROOT=Path(__file__).resolve().parents[1]
DEFAULT=ROOT/'研究结果/DC30五年退出时点-20261204/minutes'
REFIT=ROOT/'研究结果/DC30补齐数据重训-20261204'
FIELDS='ts_code,trade_time,open,high,low,close,vol'.split(',')
TIMES=tuple(f'{i//60:02}:{i%60:02}' for i in (*range(571,691),*range(781,901)))
TIMESET=set(TIMES)
def iso(d):return f'{d[:4]}-{d[4:6]}-{d[6:]}'
def path(root,d,c):return Path(root)/d/(c+'.json.gz')
def read_bars(root,d,code):
    p=path(root,d,code)
    if not p.exists():return {}
    with gzip.open(p,'rt') as f:
        z=json.load(f)
    if z['d']!=d or z['code']!=code:raise ValueError('minute file identity')
    return {r[0]:dict(zip(FIELDS[2:],r[1:])) for r in z['rows']}
def sha(data):return hashlib.sha256(data).hexdigest()
def dump(p,v):
    p.parent.mkdir(parents=True,exist_ok=True);q=p.with_suffix('.part')
    q.write_bytes((json.dumps(v,ensure_ascii=False,separators=(',',':'),allow_nan=False)+'\n').encode());q.replace(p)
def encode(p,v):
    p.parent.mkdir(parents=True,exist_ok=True);q=p.with_suffix('.part')
    b=json.dumps(v,allow_nan=False,separators=(',',':')).encode()
    q.write_bytes(gzip.compress(b,compresslevel=3,mtime=0));q.replace(p)
def read_quotes(p):
    opener=gzip.open if p.suffix=='.gz' else open
    with opener(p,'rt',encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
def verified(d,c,rows,daily,anchor=None):
    out={}; positive=0;issues=[]
    for r in rows:
        t=r['trade_time'];key=t[11:16]
        if r['ts_code']!=c or t[:10]!=iso(d):raise ValueError('wrong date/code')
        if key=='09:30' and t[11:]=='09:30:00':continue  # optional separate auction quote
        if key not in TIMESET or key in out or len(t)!=19 or t[16:]!=':00':raise ValueError('bad timestamp '+str(t))
        op,hi,lo,cl,vol=[float(r[k]) for k in FIELDS[2:]]
        if not all(map(math.isfinite,[op,hi,lo,cl,vol])) or vol<0:raise ValueError('bad numeric quote')
        if vol and (min(lo,op,cl)<=0 or op>hi+.00001 or cl>hi+.00001 or op<lo-.00001 or cl<lo-.00001):
            raise ValueError('invalid OHLC')
        if vol and (lo<daily['low']-.011 or hi>daily['high']+.011):
            issues.append(key+'_intraday_daily_extrema')
        positive+=int(vol>0)
        out[key]=[key,op,hi,lo,cl,vol]
    if anchor and '10:01' in out:
        a=out['10:01'];err=abs(a[1]-anchor['open'])>1e-6 or abs(a[-1]-anchor['vol'])>.001
        if err:issues.append('10:01_mismatch')
    if '15:00' in out and out['15:00'][-1]>0 and abs(out['15:00'][4]-daily['close'])>.011:issues.append('closing_daily_mismatch')
    return [out[x] for x in sorted(out)],dict(missing_times=sorted(TIMESET-out.keys()),positive=positive,issues=sorted(set(issues)))
def main(a):
    cal=json.loads((a.market/'cal.json').read_bytes())
    cal=[d for d in cal if d<=a.asof];idx={d:i for i,d in enumerate(cal)}
    @functools.lru_cache(12)
    def day(kind,d):
        with gzip.open(a.market/kind/(d+'.json.gz'),'rt') as f:z=json.load(f)
        return {r['ts_code']:r for r in z['rows']}
    @functools.lru_cache(4)
    def anchors(d):
        p=a.anchors/(d+'.json.gz')
        if not p.exists():return {}
        z=json.loads(gzip.decompress(p.read_bytes()))
        return {r['ts_code']:r for r in z['rows']}
    ds=collections.defaultdict(set)
    for s in a.schedules:
        for line in s.read_text().splitlines():
            r=json.loads(line)
            if r.get('U') in idx:ds[r['U']].update(z['code'] for z in r['seats'] if z['filled'] is True)
    if a.extra:
        for d,c in json.loads(a.extra.read_bytes()):ds[d].add(c)
    # A later execution clock can run out of sellable continuous minutes or fail at the closing auction.
    # Obtain following sessions for each position ending at floor or without a daily quotation;
    # any extra individually identified sessions can be requested with --extra.
    td=collections.defaultdict(dict);untraded=[]
    for d in cal:
        if d not in ds:continue
        for c in sorted(ds[d]):
            for alt in cal[idx[d]:]:
                q=day('daily',alt).get(c);l=day('stk_limit',alt).get(c)
                if not q or not q.get('vol'):
                    untraded.append([alt,c]);continue
                lo=l['down_limit'] if l else None
                td[alt][c]={'ohlc':{k:q[k] for k in ['open','high','low','close','vol']},'anchor':anchors(alt).get(c)}
                if lo is not None and q['close']>lo+1e-7:break
    manifest=a.out/'manifest.json';a.out.mkdir(parents=True,exist_ok=True)
    dump(a.out/'request.json',dict(held_U=sum(map(len,ds.values())),trading=len([(d,c) for d,v in td.items() for c in v]),
          absent_daily=sorted(set(map(tuple,untraded))),targets={d:sorted(v) for d,v in sorted(td.items())}))
    mod=load_adapter(a.adapter,a.original_adapter) if a.adapter else None;lim=Rate(a.rpm)
    def sources(d,c):
        if a.upstream:yield ('upstream_D_vintage',a.upstream/d[:4]/d/'minute'/'1min'/(c+'.csv'))
        if a.collection:yield ('archived_upstream_min',a.collection/d/(c+'.csv.gz'))
        if a.local:yield ('existing_offline_min',a.local/d/(c.replace('.','_')+'.csv.gz'))
    def save(d,c,rows,source,extra):
        p=path(a.out,d,c);q,info=verified(d,c,rows,td[d][c]['ohlc'],td[d][c]['anchor'])
        if info['issues'] and source!='vendor_stk_mins':return False
        if info['missing_times'] and source!='vendor_stk_mins':return False
        z=dict(d=d,code=c,source=source,fields=FIELDS[2:],rows=q,**info,**extra);encode(p,z);return True
    def one(d):
        codes=sorted(td[d]);missing=[];errors=[];out=[]
        for c in codes:
            p=path(a.out,d,c)
            if p.exists():continue
            for label,s in sources(d,c):
                if s.exists():
                    try:
                        if save(d,c,read_quotes(s),label,{'original_sha256':sha(s.read_bytes())}):break
                    except (ValueError,KeyError):pass
            else:missing.append(c)
        for i in range(0,len(missing),20):
            group=missing[i:i+20]
            if not mod:errors.extend(group);continue
            for retry in range(5):
                try:
                    lim.take();z=mod.query('stk_mins',dict(ts_code=','.join(group),freq='1min',start_date=iso(d)+' 09:30:00',end_date=iso(d)+' 15:00:00'),','.join(FIELDS))
                    if set(z['fields'])!=set(FIELDS) or len(z['items'])>=8000:raise ValueError('invalid response')
                    by=collections.defaultdict(list)
                    for it in z['items']:
                        row=dict(zip(z['fields'],it))
                        if row['ts_code'] not in group:raise ValueError('unexpected code')
                        by[row['ts_code']].append(row)
                    for c in group:save(d,c,by[c],'vendor_stk_mins',{'retrieved_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')})
                    break
                except Exception as e:
                    if retry==4:errors.append([group,sanitized(e)])
                    else:time.sleep(2+retry*3)
        for c in codes:
            p=path(a.out,d,c)
            if p.exists():
                b=p.read_bytes();z=json.loads(gzip.decompress(b));out.append(dict(d=d,code=c,n=len(z['rows']),positive=z['positive'],missing=z['missing_times'],issues=z['issues'],source=z['source'],sha256=sha(b)))
        return out,errors
    rs=[];errs={};print('required days',len(td),'stock days',sum(map(len,td.values())),flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=a.workers) as ex:
        futures={ex.submit(one,d):d for d in sorted(td)}
        for k,fu in enumerate(concurrent.futures.as_completed(futures),1):
            d=futures[fu];z,e=fu.result();rs.extend(z)
            if e:errs[d]=e
            if k%100==0 or e:print('completed days',k,'/',len(td),'stock days',len(rs),'error dates',len(errs),flush=True)
    r=dict(asof=a.asof,method='Frozen eligible holdings, only U and subsequent sessions through first daily close above lower limit. Existing authenticated market sources first, new retrospective vendor data solely for missing offline holdings. End-stamped 1min bars. Zero-volume rows never imply an execution.',schedules=[dict(file=str(s),sha256=sha(s.read_bytes())) for s in a.schedules],days=len(td),requested=sum(map(len,td.values())),returned=len(rs),by_source=dict(collections.Counter(x['source'] for x in rs)),errors=errs,zero_or_gaps=sum(bool(x['missing']) for x in rs),flagged=sum(bool(x['issues']) for x in rs),receipt=sorted(rs,key=lambda x:(x['d'],x['code'])))
    dump(manifest,r);print('DONE', {k:r[k] for k in ['days','requested','returned','by_source','zero_or_gaps','flagged']},flush=True)
    if errs:raise SystemExit(1)
def audit(a):
    m=json.loads((a.out/'manifest.json').read_bytes())
    full=collections.Counter();by_year=collections.defaultdict(collections.Counter)
    hh=hashlib.sha256();exceptions=[]
    groups=collections.defaultdict(list)
    for r in m['receipt']:groups[r['d']].append(r)
    for d,rs in sorted(groups.items()):
        daily=json.loads(gzip.decompress((a.market/'daily'/(d+'.json.gz')).read_bytes()))
        md={r['ts_code']:r for r in daily['rows']}
        amp=a.anchors/(d+'.json.gz')
        ax={r['ts_code']:r for r in json.loads(gzip.decompress(amp.read_bytes()))['rows']} if amp.exists() else {}
        for r in rs:
            c=r['code'];p=path(a.out,d,c);q=md[c];data=p.read_bytes()
            if sha(data)!=r['sha256']:raise ValueError('quote SHA check failed')
            hh.update((d+' '+c+' '+sha(data)+'\n').encode())
            z=json.loads(gzip.decompress(data));bars={x[0]:x[1:] for x in z['rows']}
            anchor=ax.get(c);b=bars.get('10:01');last=bars.get('15:00')
            same=bool(anchor and b and abs(b[0]-anchor['open'])<1e-7 and abs(b[4]-anchor['vol'])<1e-5)
            close_ok=last is not None and last[4]>0 and all(abs(k-q['close'])<1e-7 for k in last[:4])
            info=dict(stock_days=1,whole_grid=int(set(bars)==TIMESET),end_bars=len(bars),pos_bars=sum(v[4]>0 for v in bars.values()),available_independent_1001=int(anchor is not None),matching_independent_1001=int(same),closing_singleprice_volume=int(close_ok),stock_days_1458_positive=int('14:58' in bars and bars['14:58'][4]>0),stock_days_1459_positive=int('14:59' in bars and bars['14:59'][4]>0))
            if not close_ok or z['issues'] or z['missing_times'] or (anchor and not same):exceptions.append({'d':d,'c':c,'issues':z['issues'],'missing':z['missing_times'],'close_ok':close_ok,'anchor_mismatch':bool(anchor and not same)})
            full.update(info);by_year[d[:4]].update(info)
    result=dict(asof=a.asof,source=m['by_source'],full=full,by_year=by_year,exceptions=exceptions,aggregate_SHA256=hh.hexdigest())
    dump(a.out.parent/'minute-scan-audit.json',result);print('FULL AUDIT',dict(full),'exceptions',exceptions[:6],flush=True)


def auction_sample(a):
    req=json.loads((a.out/'request.json').read_bytes())['targets']
    months={}
    for d in sorted(req):months.setdefault(d[:6],d)
    cap=Rate(150);mod=load_adapter(a.adapter,a.original_adapter)
    fields='trade_date,ts_code,open,high,low,close,vol,amount'.split(',')
    def run_one(arg):
        api,d,c=arg
        with gzip.open(a.market/'daily'/(d+'.json.gz'),'rt') as f:daily=next(v for v in json.load(f)['rows'] if v['ts_code']==c)
        expected=daily['open' if api.endswith('_o') else 'close']
        for retry in range(3):
            try:
                cap.take();v=mod.query(api,{'trade_date':d,'ts_code':c},','.join(fields))
                if set(v['fields'])!=set(fields):raise ValueError('auction schema')
                rows=[dict(zip(v['fields'],r)) for r in v['items']]
                if len(rows)>1 or any(r['trade_date']!=d or r['ts_code']!=c for r in rows):raise ValueError('auction identity')
                r=rows[0] if rows else {}
                positive=bool(r.get('vol') and (r.get('amount') or 0)>0)
                same=positive and all(abs(r[k]-expected)<.000001 for k in ('open','high','low','close'))
                mean=positive and abs(r['amount']/r['vol']-expected)<=.01001
                return dict(api=api,d=d,code=c,daily=expected,raw=r,positive=positive,single_price_matches_daily=same,average_within_cent=mean)
            except Exception as e:
                if retry==2:return dict(api=api,d=d,code=c,error=sanitized(e))
                time.sleep(2+3*retry)
    runs=[(api,d,c) for d in months.values() for c in req[d] for api in ('stk_auction_o','stk_auction_c')]
    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:rv=list(ex.map(run_one,runs))
    count={}
    for api in ('stk_auction_o','stk_auction_c'):
        z=[x for x in rv if x['api']==api];count[api]=dict(n=len(z),available=sum(bool(x.get('raw')) for x in z),positive=sum(bool(x.get('positive')) for x in z),single_price_positive_matches_daily=sum(bool(x.get('single_price_matches_daily')) for x in z),auction_amount_div_shares_within_cent_of_daily=sum(bool(x.get('average_within_cent')) for x in z),errors=sum('error' in x for x in z))
        for k in ('open','close','high','low'):
            count[api][k+'_matches_daily']=sum(bool(x.get('raw')) and abs(x['raw'][k]-x['daily'])<1e-8 for x in z)
    dest=a.out.parent/'auction-independent-sample.json'
    dump(dest,dict(scope='first available trading U/continuation date of each month, all target codes on those dates; independent price/volume proxy audit only, never brokerage proof',days=list(months.values()),counts=count,records=rv))
    print('AUCTION',count,flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--schedules',nargs='+',type=Path,default=[REFIT/q/'schedule-actual-exit.jsonl' for q in ('retrained','complete-training')])
    for k,default in [('out',DEFAULT),('market',Path('/tmp/a5limit')),('anchors',Path('/tmp/dc30firstboard/exec/minutes')),('upstream',Path('/tmp/dc30-20view-vintage/data/raw')),('collection',Path('/tmp/dc30-20view-probe/minutes')),('local',None),('adapter',None),('original-adapter',None),('extra',None)]:p.add_argument('--'+k,type=Path,default=default)
    p.add_argument('--asof',default='20261204');p.add_argument('--rpm',type=int,default=335);p.add_argument('--workers',type=int,default=14)
    p.add_argument('--auction-sample',action='store_true',help='Separately validate auction records on the first target trading day of each month')
    p.add_argument('--audit',action='store_true',help='Independently reread all normalized bars against their receipts and the previous 10:00 timestamps')
    a=p.parse_args()
    if a.audit:audit(a)
    elif a.auction_sample:auction_sample(a)
    else:main(a)
