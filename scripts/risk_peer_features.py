#!/usr/bin/env python3
"""D-close, leave-one-stock-out breadth and turnover among sector peers touching a normal limit.

Default uses frozen neutral D tape. --prepare builds that tape from point-in-time inputs
and the dated market data cache. This script never reads credentials or requests data.
"""
import argparse,bisect,collections,gzip,hashlib,json,math,re,statistics
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1];RS=ROOT/'研究结果'
OUT=RS/'DC30尾部风险-20261204'
FEATURES=('peer_sealed_count','peer_broken_count','peer_seal_rate','peer_log_amount_vs_median')
SWITCH='20211213'
def rows(p):
    with (gzip.open(p,'rt',encoding='utf8') if str(p).endswith('.gz') else open(p,encoding='utf8')) as f:
        for l in f:
            if l.strip():yield json.loads(l)
def load(p):
    with (gzip.open(p,'rt',encoding='utf8') if str(p).endswith('.gz') else open(p,encoding='utf8')) as f:return json.load(f)
def write(p,records):
    tmp=p.with_suffix('.part');p.parent.mkdir(parents=True,exist_ok=True)
    with open(tmp,'wb') as raw,gzip.GzipFile(filename='',fileobj=raw,mode='wb',mtime=0,compresslevel=6) as f:
        for r in records:f.write((json.dumps(r,ensure_ascii=False,allow_nan=False,separators=(',',':'))+'\n').encode())
    tmp.replace(p)
def digest(p):
    h=hashlib.sha256()
    with open(p,'rb') as f:
        for b in iter(lambda:f.read(1048576),b''):h.update(b)
    return h.hexdigest()
def manifest(folder):
    fs=sorted(folder.glob('*.json.gz'));h=hashlib.sha256()
    for p in fs:h.update((p.name+' '+digest(p)+'\n').encode())
    return {'files':len(fs),'manifest_sha256':h.hexdigest()}
def mkindex(intervals):
    table=collections.defaultdict(set)
    for r in intervals:
        if r['start'] and r['sector'] and (not r['end'] or r['end']>=r['start']):
            table[(r['version'],r['ts_code'])].add((r['start'],r['end'] or '99999999',r['sector']))
    return table
def asof(table,d,c):
    """Never apply the 2021 index definitions to dates before the index cutover."""
    v='SW2014' if d<SWITCH else 'SW2021'
    periods=table.get((v,c),())
    if not periods:return None,'no_interval'
    # Keep both transition endpoints out; ties/overlaps are accepted only when the sector agrees.
    # avoids assuming when in the publication day an addition or removal was public.
    if any(d in (a,b) for a,b,_ in periods):return None,'boundary'
    valid={sector for a,b,sector in periods if a<d<b}
    if len(valid)==1:return valid.pop(),'unique'
    return None,'ambiguous' if valid else 'gap'
def tick(x):return None if x is None else round(x*100)
def ordinary(l,q):
    p=tick(l.get('pre_close') or q['pre_close']);hi=tick(l.get('up_limit'));lo=tick(l.get('down_limit'))
    return p and hi==max(p+1,(11*p+5)//10) and lo==max(1,min(p-1,(9*p+5)//10))
def logrel(own,others):
    if own is None or own<=0:return None
    valid=[r for r in others if r is not None and r>0]
    return math.log(own/statistics.median(valid)) if valid else None
def for_day(d,targets,tape,members):
    by={};g=collections.defaultdict(list)
    for r in tape:
        c=r['ts_code']
        if r['date']!=d or c in by or r['kind'] not in ('U','Z'):raise ValueError('mixed date, duplicate or invalid event')
        if r['amount'] is not None and (not math.isfinite(r['amount']) or r['amount']<=0):raise ValueError('invalid D amount')
        sec,_=asof(members,d,c);by[c]=(r['kind'],r['amount'])
        if sec:g[sec].append((c,*by[c]))
    result=[]
    if len(set(targets))!=len(targets):raise ValueError('duplicate target on D')
    for c in sorted(targets):
        sector,why=asof(members,d,c)
        if c not in by or by[c][0]!='U':raise ValueError(f'target not a confirmed D seal: {d}/{c}')
        if not sector:
            vals=(None,)*4;n=0
        else:
            peers=[u for u in g[sector] if u[0]!=c];n=len(peers);sealed=sum(u[1]=='U' for u in peers)
            vals=(sealed,n-sealed,sealed/n if n else None,logrel(by[c][1],[u[2] for u in peers]))
        result.append((dict(date=d,ts_code=c,features=dict(zip(FEATURES,vals))),sector,why,n))
    return result

def fingerprint(lines):
    h=hashlib.sha256()
    for line in lines:h.update((line+'\n').encode('utf8'))
    return h.hexdigest()

def freeze_day_evidence(d,targets,tape):
    codes=sorted(targets);as_seen=set()
    if not codes or len(codes)!=len(set(codes)):raise ValueError('empty or duplicate candidate codes')
    touch={}
    for r in tape:
        c=r['ts_code']
        if r['date']!=d or c in touch or r['kind'] not in ('U','Z'):raise ValueError('invalid daily touch manifest')
        a=r['amount']
        if a is not None and (not math.isfinite(a) or a<=0):raise ValueError('invalid daily amount')
        touch[c]=json.dumps([c,r['kind'],float(a) if a is not None else None],ensure_ascii=False,separators=(',',':'))
        if r['kind']=='U':as_seen.add(c)
    if not set(codes)<=as_seen:raise ValueError('candidate missing from D sealed events')
    return dict(date=d,candidate_n=len(codes),candidate_keys_sha256=fingerprint(codes),touch_n=len(touch),
                touch_records_sha256=fingerprint(touch[c] for c in sorted(touch)))

def score_frozen_day(d,codes,tape,intervals,evidence):
    if freeze_day_evidence(d,codes,tape)!=evidence:raise ValueError('D manifest mismatch: candidate codes or touch evidence differ')
    mem=mkindex(intervals)
    return [r for r,_,_,_ in for_day(d,codes,tape,mem)]

def score_file_day(d,src,tape_file,interval_file,evidence_file,out):
    if not re.fullmatch(r'[0-9]{8}',d):raise ValueError('expected YYYYMMDD')
    # Works with a day-only or multi-day JSONL archive, never reads a T/U result field.
    raw=[r['ts_code'] for r in rows(src) if r['date']==d]
    tape=[r for r in rows(tape_file) if r['date']==d]
    cert=[r for r in rows(evidence_file) if r['date']==d]
    if len(cert)!=1:raise ValueError('expected exactly one independently frozen D manifest')
    r=score_frozen_day(d,raw,tape,rows(interval_file),cert[0]);write(out,r)
    return dict(date=d,candidates=len(r),touch_events=len(tape),sha256=digest(out))

def extract_targets(args):
    target=collections.defaultdict(set)
    for p in (args.warm,args.main):
        for r in rows(p):
            # only the signal key is used from the two evaluation ledgers
            d,c=r['date'],r['ts_code']
            if c in target[d]:raise ValueError('duplicated cohort definition')
            target[d].add(c)
    return target
def prepare(a,target):
    days=sorted(target);mi=a.market_raw;pr=a.pre_raw;external=a.source_dir;nat=load(mi/'basic.json')
    sections={}
    for vers,folder,idcode,stk in [('SW2014','index_member','index_code','con_code'),('SW2021','index_member_all','l1_code','ts_code')]:
        catalog={v['index_code'] for v in load(external/(vers+'.json.gz'))};rec=[]
        for c in sorted(catalog):
            for f in ('Y','N'):
                z=load(external/folder/(c+'_'+f+'.json.gz'))
                for x in z:
                    if x[idcode]!=c:raise ValueError('mismatched membership query')
                    rec.append(dict(version=vers,ts_code=x[stk],start=x['in_date'],end=x['out_date'],sector=c))
        sections[vers]=rec
    write(a.out/'peer-memberships.jsonl.gz',[r for version in ['SW2014','SW2021'] for r in sections[version]])
    events={};entrydays=collections.defaultdict(set);raw_ind=collections.defaultdict(collections.Counter)
    files=sorted((external/'limit_list_d').glob('*.gz'))
    for p in files:
        for x in load(p):
            d,c=x['trade_date'],x['ts_code'];kind=x['limit']
            if d not in target or kind not in ('U','Z'):raise ValueError('outside requested D or event')
            if (d,c) in events:raise ValueError('duplicate event list record')
            amount=x['amount'] if (x.get('amount') or 0)>0 else None
            events[(d,c)]=(kind,amount);entrydays[kind].add(d)
            if x.get('industry'):raw_ind[c][x['industry']]+=1
    for label in ('U','Z'):
        if entrydays[label]!=set(days):raise ValueError(f'incomplete {label} event download')
    meta={k:load(mi/'validation'/(k+'.json')) for k in ('st_by_day','name_st_by_day','delist_by_day')}
    names=collections.defaultdict(list)
    # Date-effective name intervals augment the daily ST lists for the 2020-21 warmup.
    for p in (pr/'nameyear').glob('*.gz'):
        for x in load(p):
            if x['start_date']:names[x['ts_code']].append(x)
    for p in (pr/'namedelist').glob('*.gz'):
        for x in load(p):
            if x['start_date']:names[x['ts_code']].append(x)
    risk={}
    for c,rr in names.items():
        zz=[(x['start_date'],x['end_date'] or '99999999') for x in rr if
            re.match(r'^S?\*?ST',(x['name'] or '').upper().replace(' ','')) or
            (x['name'] or '').endswith('退') or '退市' in (x['name'] or '') or '退市整理' in str(x['change_reason'])]
        if zz:risk[c]=zz
    ct=collections.Counter();daily_stats={};complete=[]
    for i,d in enumerate(days):
        root=pr if d<'20211206' else mi
        raw=load(root/'daily'/(d+'.json.gz'))['rows']; lim={r['ts_code']:r for r in load(root/'stk_limit'/(d+'.json.gz'))['rows']}
        if root==mi:excluded=set().union(*(v[d] for v in meta.values()))
        else:
            excluded={v['ts_code'] for v in load(root/'stock_st'/(d+'.json.gz'))['rows']}
            excluded.update(c for c,z in risk.items() if any(t<=d<=u for t,u in z))
        tags=collections.Counter();target_found=set()
        for r in raw:
            c=r['ts_code'];l=lim.get(c)
            if not l or not (r.get('vol') or 0)>0 or not l.get('up_limit') or tick(r.get('high'))!=tick(l['up_limit']):continue
            b=nat.get(c)
            if c in excluded or not b or b['market']!='主板' or b['list_date']>=d or (b.get('delist_date') and b['delist_date']<d):continue
            if d<'20210406' and c.endswith('.SZ') and '002001'<=c[:6]<='004999':continue
            if b['list_date']>='20230410' and i-bisect.bisect_left(days,b['list_date'])<5:continue
            if not ordinary(l,r) or tick(r['low'])<tick(l['down_limit']):continue
            kind='U' if tick(r['close'])==tick(l['up_limit']) else 'Z'
            if kind=='U' and c in target[d]:target_found.add(c)
            e=events.get((d,c));am=None
            if e and e[0]==kind:am=e[1];tags['tape_event_agrees']+=1
            elif e:tags['vendor_class_mismatch']+=1
            else:tags['missing_vendor_event']+=1
            if am is None:tags['amount_missing']+=1
            complete.append(dict(date=d,ts_code=c,kind=kind,amount=am))
            tags[kind]+=1
        if target_found!=target[d]:raise ValueError(('D universe differs from frozen seals',d,sorted(target[d]-target_found)))
        ct.update(tags);daily_stats[d]=dict(tags)
    write(a.out/'peer-touch-tape.jsonl.gz',complete)
    return dict(raw_fetch=manifest(external/'limit_list_d'),membership_fetch={k:manifest(external/k) for k in ('index_member','index_member_all')},
                vendor_events=len(events),vendor_distinct_stocks_with_industry=len(raw_ind),vendor_stocks_exhibiting_a_changed_literal_industry=sum(len(v)>1 for v in raw_ind.values()),
                raw_market=dict(ct),daily_source_reconciliation=daily_stats,
                membership_intervals={v:len(x) for v,x in sections.items()},
                data_quality_note='Eligibility from actual D price, trading volume and statutory limits. Amount supplied only for date/code matching vendor U/Z records. Industry strings on that table not used.')
def run(args):
    args.out.mkdir(parents=True,exist_ok=True);target=extract_targets(args);prep=None
    if args.prepare:
        prep=prepare(args,target)
        (args.out/'peer-source-audit.json').write_text(json.dumps(prep,indent=1,ensure_ascii=False)+'\n',encoding='utf8')
    t=args.out/'peer-touch-tape.jsonl.gz';m=args.out/'peer-memberships.jsonl.gz'
    mem=mkindex(rows(m));dd=collections.defaultdict(list)
    for r in rows(t):dd[r['date']].append(r)
    if dd.keys()!=target.keys():raise ValueError('different D universe for sector tape')
    write(args.out/'peer-day-manifests.jsonl.gz',(freeze_day_evidence(d,target[d],dd[d]) for d in sorted(target)))
    per=collections.defaultdict(collections.Counter);miss=collections.defaultdict(collections.Counter);out=[];peerct=collections.Counter()
    for d in sorted(target):
        seg='warm' if d<'20211206' else 'evaluation'
        for x,sector,why,n in for_day(d,target[d],dd[d],mem):
            out.append(x);v=x['features'];per[seg]['rows']+=1;per[seg]['industry_'+why]+=1
            if sector and n==0:per[seg]['zero_observed_peers']+=1
            miss[seg].update(k for k in FEATURES if v[k] is None)
        for r in dd[d]:
            _,why=asof(mem,d,r['ts_code']);peerct[why]+=1
    dest=args.out/'peer.jsonl.gz';write(dest,out)
    check=collections.Counter((r['date'] for r in out));latest=max(check)
    write(args.out/'latest-peer.jsonl.gz',(r for r in out if r['date']==latest))
    summary=dict(method='Date-effective Shenwan L1 industry using both current and former membership intervals. No fallback or current-industry fill.',
                 dates=[min(target),latest],days=len(target),rows=len(out),latest_rows=check[latest],features=FEATURES,
                 provenance_by_segment={s:dict(v) for s,v in per.items()},missing_by_segment={s:{k:v[k] for k in FEATURES} for s,v in miss.items()},
                 touch_tape_industry_resolution=dict(peerct),cutover=SWITCH,legacy_versions='SW2014 through 20211210; SW2021 from 20211213. Using the index-series activation date.',
                 membership_edges='In-date and out-date treated as unknown on the boundary day; require unique matching industry, no future membership to fill unclassified days.',
                 metric='Counts among other regular non-ST mainboard limit touches (first or later boards). Ratio U/(U+Z) on known classified peers, no peers gives null. Log ratio is ln(own CNY / median observed other touched-peer CNY), no own or other valid amount gives null.',
                 data_boundary='D official close or afterwards, before T auction. Historical vendor interval data can be revised and exact vintage is not supplied.',
                 source_sha256={'warm_target':digest(args.warm),'main_target':digest(args.main),'neutral_D_tape':digest(t),'historical_memberships':digest(m)},
                 peer_sha256=digest(dest))
    (args.out/'peer-audit.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    return summary

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--prepare',action='store_true')
    for name,path in [('warm',RS/'DC30首板盈1至盈10-20261204/prehistory-input.jsonl.gz'),('main',RS/'DC30原生首板-20261204/input.jsonl.gz'),
       ('out',OUT),('source-dir','/tmp/dc30peers'),('market-raw','/tmp/a5limit'),('pre-raw','/tmp/dc30_rank5/pre')]:
        p.add_argument('--'+name,type=Path,default=Path(path))
    p.add_argument('--freeze-manifest',action='store_true',help='Write evidence from independently verified D candidate and touch inputs; does not itself establish source completeness')
    p.add_argument('--asof',help='Score only this YYYYMMDD using a separately frozen complete D evidence manifest')
    for name in ('day-candidates','day-tape','day-memberships','day-manifest','day-output'):
        p.add_argument('--'+name,type=Path)
    a=p.parse_args()
    if a.freeze_manifest:
        if a.prepare or not all([a.asof,a.day_candidates,a.day_tape,a.day_output]):
            p.error('freeze needs --asof --day-candidates --day-tape --day-output, without --prepare')
        d=a.asof
        codes=[z['ts_code'] for z in rows(a.day_candidates) if z['date']==d]
        touch=[z for z in rows(a.day_tape) if z['date']==d]
        r=freeze_day_evidence(d,codes,touch);write(a.day_output,[r])
    elif a.asof:
        if a.prepare or not all([a.day_candidates,a.day_tape,a.day_memberships,a.day_manifest,a.day_output]):
            p.error('single day needs --day-candidates --day-tape --day-memberships --day-manifest --day-output, without --prepare')
        r=score_file_day(a.asof,a.day_candidates,a.day_tape,a.day_memberships,a.day_manifest,a.day_output)
    else:r=run(a)
    print(json.dumps(r,ensure_ascii=False))
if __name__=='__main__':main()
