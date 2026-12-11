"""Write-once pre-entry DC30 research freezes and end-of-day, evidence-pinned receipts.

All prices are read from verified blob IDs of a-share-top3-data. The source checkout
is read-only. No orders, quote-provider calls, scheduler or upstream writes.
"""
import argparse, collections, datetime as dt, gzip, hashlib, json, math, os, re, subprocess, sys, tempfile
from pathlib import Path
from zoneinfo import ZoneInfo
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import source_rank_outcome as pricing
from dc30.exit_policy import planned_exit_fields
BJ=ZoneInfo('Asia/Shanghai')
REPO='njedu2023-prog/a-share-top3-data'
PREFIX='data/dc30_exit_archive'
RANK=('promotion_rank','old_rank','new_rank')
FREEZE='dc30.forward-loss.freeze.v1'
RECEIPT='dc30.forward-loss.settlement.v1'

def need(x,message):
    if not x:raise ValueError(message)
def date(d):
    need(isinstance(d,str) and re.fullmatch(r'[0-9]{8}',d),'invalid date')
    return dt.datetime.strptime(d,'%Y%m%d').date()
def fmt(d):return d.strftime('%Y%m%d')
def sha(b):return hashlib.sha256(b).hexdigest()
def read(p):return json.loads(Path(p).read_bytes())
def packed(o):return (json.dumps(o,indent=2,ensure_ascii=False,allow_nan=False)+'\n').encode()
def expected(d):
    p=date(d);out=[]
    while len(out)<2:
        p+=dt.timedelta(days=1)
        if p.weekday()<5:out.append(fmt(p))
    return tuple(out)
def validate_stamp(d,now):
    need(now.tzinfo is not None,'timezone required')
    t,_=expected(d)
    earliest=dt.datetime.combine(date(d),dt.time(15),BJ)
    deadline=dt.datetime.combine(date(t),dt.time(9,15),BJ)
    need(earliest<=now<deadline,'not within D-close to earliest following opening auction window')

def publish_once(path,body):
    """Concurrent-safe and interruption-safe, no overwrite or partial visible file."""
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        tmp=f.name
        try:f.write(body);f.flush();os.fsync(f.fileno())
        except BaseException:os.unlink(tmp);raise
    try:os.link(tmp,path)
    except FileExistsError:
        if path.read_bytes()!=body:raise ValueError('existing immutable file differs: '+str(path))
    finally:os.unlink(tmp)
    return path

def verified_ranks(rows,universe):
    n=len(universe);need(len(rows)==n and len({r['ts_code'] for r in rows})==n,'incomplete or duplicate pool')
    for row in rows:
        c=row['ts_code'];need(re.fullmatch(r'(?:60[0-9]{4}\.SH|00[0-9]{4}\.SZ)',c) and c in universe and universe[c]==row['name'],'security differs from independent pool')
    for k in RANK:need(all(type(r[k]) is int for r in rows) and sorted(r[k] for r in rows)==list(range(1,n+1)),'invalid '+k)
    return sorted(rows,key=lambda r:r['new_rank'])

def freeze(model,folds,protocol,panel,audit,vintage,book,now=None):
    z=read(model);d=z['D'];now=now or dt.datetime.now(BJ);validate_stamp(d,now)
    au=read(audit);v=read(vintage);p=Path(panel)
    need(z['source_repo']==v['upstream']==au['input_manifest']['repository']==REPO,'untrusted source')
    need(z['source_head']==v['head']==au['input_manifest']['head'] and re.fullmatch(r'[a-f0-9]{40}',z['source_head']),'upstream version mismatch')
    need(sha(p.read_bytes())==au['sha256'] and sha(Path(vintage).read_bytes())==au['input_manifest']['sha256'],'input hashes disagree')
    need(au['dates'][d]['pool_complete_under_snapshots'] is True,'D pool not verified')
    with gzip.open(p,'rt',encoding='utf8') as f:sl=[r for r in map(json.loads,f) if r['date']==d]
    universe={r['ts_code']:r['name'] for r in sl}
    need(len(sl)==len(universe)==au['dates'][d]['counts'].get('candidates',0),'independent count failed')
    foldfile=read(folds);sub=foldfile.get(d[:6],{});need(bool(sub),'missing corresponding fold')
    # Candidate producer hashes its compact canonical form.
    need(sha(json.dumps(sub,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode())==z['fold_sha256'],'frozen fit fingerprint mismatch')
    need(z['latest_label_dates']==sub['latest_label_dates'] and z['latest_label_dates'] and all(x and date(x)<date(d) for x in z['latest_label_dates'].values()),'unmatured training outcome')
    rr=verified_ranks(z['rows'],universe)
    for rank,score in [('promotion_rank','promotion_score'),('old_rank','old_score'),('new_rank','profit_score')]:
        need(all(type(r.get(score)) in (int,float) and math.isfinite(r[score]) for r in rr),'score missing or invalid: '+score)
        need([r[rank] for r in sorted(rr,key=lambda r:(-r[score],r['ts_code']))]==list(range(1,len(rr)+1)),'score order mismatch: '+rank)
    t,u=expected(d)
    record=dict(schema=FREEZE,D=d,T=t,U=u,calendar_status='PROVISIONAL_WEEKDAYS_ONLY',timing='PRE_ENTRY',
        created_at=now.astimezone(BJ).isoformat(timespec='seconds'),source_repo=REPO,source_head=z['source_head'],
        d_asof_commit=v['dates'][d]['asof_commit'],input_sha256={k:sha(Path(x).read_bytes()) for k,x in dict(model=model,folds=folds,protocol=protocol,panel=panel,audit=audit,vintage=vintage).items()},
        model_id=z['model_id'],fold_sha256=z['fold_sha256'],latest_label_dates=z['latest_label_dates'],pool_size=len(rr),
        arms={'old_rank':'frozen tech_10','new_rank':z['model_id']},cost=.0045,**planned_exit_fields(u),rows=rr)
    return publish_once(Path(book)/d/'freeze.json',packed(record))

def blob(data):return hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()
class Snapshot:
    def __init__(self,repo,head,cache=None):
        self.repo=repo;self.head=head;self.cache=Path(cache) if cache else None;self.used={}
        url=self.git('config','--get','remote.origin.url').decode().strip().removesuffix('.git')
        need(url=='https://github.com/'+REPO and re.fullmatch('[0-9a-f]{40}',head),'expected pinned HTTPS source')
        need(self.git('rev-parse',head+'^{commit}').decode().strip()==head,'pin is not a source commit')
        self.index={}
        for row in self.git('ls-tree','-rz',head,'data/raw',PREFIX).split(b'\0'):
            if not row:continue
            desc,path=row.split(b'\t',1);mode,kind,key=desc.split(); 
            if kind==b'blob' and mode in (b'100644',b'100755'):self.index[path.decode()]=key.decode()
    def git(self,*args):
        return subprocess.check_output(['git','-C',str(self.repo),*args],env={**os.environ,'GIT_TERMINAL_PROMPT':'0','GIT_OPTIONAL_LOCKS':'0','GIT_NO_LAZY_FETCH':'1'},stderr=subprocess.PIPE)
    def get(self,name):
        key=self.index.get(name)
        if not key:return None
        data=None
        if self.cache and (self.cache/name).is_file():
            candidate=(self.cache/name).read_bytes()
            if blob(candidate)==key:data=candidate
        if data is None:data=self.git('cat-file','blob',key)
        need(blob(data)==key,'bad source blob: '+name);self.used[name]=key
        return data

def official(info,d):
    need(info.get('D')==d and info.get('provider')=='trade_cal' and info.get('exchange')=='SSE','invalid source calendar')
    ds=info['days'];seq=[x['cal_date'] for x in ds]
    need(seq and seq[0]==d and all(date(b)-date(a)==dt.timedelta(days=1) for a,b in zip(seq,seq[1:])),'gapped exchange calendar')
    need(all(str(x['is_open']) in ('0','1') for x in ds),'unknown open flag')
    opens=[x['cal_date'] for x in ds if str(x['is_open'])=='1']
    need(len(opens)>=3 and opens[0]==d and opens[1:3]==[info['T'],info['U']],'T/U not adjacent')
    return opens

def carry(c,o,t,u,calendar,workspace,asof,stage):
    """Carry only across a proven halt, a whole-day floor or a fully observed unsellable U path."""
    if o['filled'] is not True or o['slot_return'] is not None or not u or u>asof:return None
    def dayrow(s,kind):
        return pricing._daily_file(workspace/s[:4]/s/kind,s).get(c) or {}
    previous=pricing._positive(dayrow(t,'daily.csv').get('close'))
    if not previous:return None
    mult=1.;sid=u
    while True:
        for rf in ('daily.csv','stk_limit.csv'):stage(sid,rf)
        q=dayrow(sid,'daily.csv');lim=dayrow(sid,'stk_limit.csv')
        suspended=pricing._num(q.get('vol'))==0 and pricing._num(q.get('amount'))==0
        if not suspended:
            ref,origin=pricing.reference(q)
            low,high,close,volume,dl,ul=[pricing._positive(z) for z in (q.get('low'),q.get('high'),q.get('close'),q.get('vol'),lim.get('down_limit'),lim.get('up_limit'))]
            if not all((ref,low,high,close,volume,dl,ul)) or not dl< ul or not (dl-1e-7<=low<=close<=high<=ul+1e-7):return None
            if origin=='inferred_verified' and not pricing.matched_limit_pair(ref,lim):return None
            mult*=previous/ref;previous=close
            floor_all=abs(high-dl)<1e-7
            if sid==u and not floor_all and o['status']!='U_NO_VERIFIED_EXIT_THROUGH_CLOSE':return None
            if sid!=u and not floor_all:
                stage(sid,'minute/1min/'+c+'.csv',True)
                bars=pricing._bars(workspace/sid[:4]/sid/'minute/1min'/(c+'.csv'),sid,c)
                for m in (*range(571,691),*range(781,898),900):
                    tm=f'{m//60:02}:{m%60:02}:00';b=bars.get(tm);vol=pricing._num((b or {}).get('vol'))
                    if vol is None or vol<0:return {'status':'CARRY_MINUTE_UNVERIFIED'}
                    if vol==0:continue
                    px=pricing._positive(b.get('close' if m==900 else 'open'))
                    if not pricing._between(px,dl,ul) or not pricing._between(px,low,high) or not pricing._between(px,pricing._positive(b.get('low')),pricing._positive(b.get('high'))):return {'status':'CARRY_MINUTE_UNVERIFIED'}
                    if m==900 and abs(px-close)>1e-7:return {'status':'CARRY_MINUTE_UNVERIFIED'}
                    if px>dl+1e-7:return dict(status='CLOSED',net_return=px*mult/o['entry_price']-1-pricing.COST,exit_date=sid,exit_time=tm)
        nxt=pricing._next(calendar,sid,False)
        if not nxt or nxt>asof:return {'status':'PENDING_CARRY' if asof<expected(sid)[0] else 'CARRY_CALENDAR_UNVERIFIED'}
        sid=nxt

def settle_body(f,asof,main,extra,workspace):
    d=f['D'];date(asof);need(f['schema']==FREEZE and f['timing']=='PRE_ENTRY' and d<=asof,'bad freeze or cutoff')
    main.used.clear()
    if extra:extra.used.clear()
    t0,u0=expected(d);need([t0,u0]==[f['T'],f['U']],'invalid expected calendar')
    dt_created=dt.datetime.fromisoformat(f['created_at']);validate_stamp(d,dt_created)
    need(date(asof)>=dt_created.astimezone(BJ).date(),'receipt cutoff predates the pre-entry freeze')
    verified_ranks(f['rows'],{r['ts_code']:r['name'] for r in f['rows']})
    need(f['pool_size']==len(f['rows']) and f['source_repo']==REPO,'invalid frozen universe')
    info=(extra.get(f'{PREFIX}/calendar/{d}.json') if extra else None)
    observed=sorted({p.split('/')[3] for p in main.index if re.fullmatch(r'data/raw/\d{4}/\d{8}/daily\.csv',p) and p.split('/')[3]<=asof})
    if info:
        cal=official(json.loads(info),d);t,u=cal[1:3];cs='CONFIRMED_SOURCE_TRADE_CAL'
    else:
        t=pricing._next(observed,d,False);u=pricing._next(observed,t,False)
        cal=[x for x in (d,t,u) if x]
        cs='CONFIRMED_ADJACENT_SOURCE_SESSIONS' if u else 'PARTIAL_SOURCE_SESSIONS' if t else 'PROVISIONAL_WEEKDAYS_ONLY'
    codes=[r['ts_code'] for r in f['rows']]
    # Stage only specifically attested files under the names consumed by label_day.
    def stage(sid,relative,minute=False):
        if not sid or sid>asof:return
        base=f'data/raw/{sid[:4]}/{sid}/{relative}'
        val=None
        if minute and extra:val=extra.get(f'{PREFIX}/sessions/{sid}/{relative}')
        if val is None:val=main.get(base)
        if val is not None:
            dest=workspace/sid[:4]/sid/relative;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(val)
    for sid in (t,u):
        for rel in ('daily.csv','stk_limit.csv'):stage(sid,rel)
    for c in codes:stage(u,'minute/1min/'+c+'.csv',True)
    source=pricing.label_day(workspace,d,codes,calendar=cal,calendar_verified=True,asof=asof,exit_clock=pricing.DATED_POLICY)
    rr=[]
    for row in f['rows']:
        c=row['ts_code'];o=source[c];st=o['status']
        if (not t and asof<t0) or (t and asof<t):st='PENDING_ENTRY'
        elif not t:st='T_CALENDAR_UNVERIFIED'
        elif o['filled'] is False:st='NO_FILL'
        elif o['filled'] is True and ((not u and asof<expected(t)[0]) or (u and asof<u)):st='PENDING_EXIT'
        elif o['filled'] is True and not u:st='U_CALENDAR_UNVERIFIED'
        v=dict(**{k:row[k] for k in ('ts_code','name',*RANK)},status=st,source_status=o['status'],
               net_return=o['slot_return'],filled=o['filled'],exit_date=o['exit_date'],exit_time=o['exit_time'])
        if t and u and u<=asof:
            update=carry(c,o,t,u,sorted(set(cal)|set(observed)),workspace,asof,stage)
            if update:v.update(update)
        rr.append(v)
    def summary(k):
        s=[r for r in rr if r[k]<=2];n=len(s);a=[r['net_return'] for r in s if r['net_return'] is not None]
        return dict(nominated=n,known=len(a),closed=sum(r['status']=='CLOSED' for r in s),
                    cash=sum(r['status']=='NO_FILL' for r in s),unknown=n-len(a),paired_day_eligible=n>0 and len(a)==n,
                    daily_mean=sum(a)/n if n and len(a)==n else None)
    return dict(schema=RECEIPT,D=d,T=t or t0,U=u or (expected(t)[0] if t else u0),asof=asof,calendar_status=cs,
        verified_T=t,verified_U=u,planned_exit_clock=pricing.policy_for_exit_date(u) if u else None,source_repo=REPO,source_head=main.head,archive_head=extra.head if extra else None,
        evidence={'main':main.used.copy(),'archive':extra.used.copy() if extra else {}},
        coverage=dict(collections.Counter(r['status'] for r in rr)),arms={k:summary(k) for k in ('old_rank','new_rank')},rows=rr)

def settle(path,asof,main,extra=None,now=None):
    f=read(path);now=(now or dt.datetime.now(BJ)).astimezone(BJ)
    need(date(asof)<=now.date(),'future cutoff')
    if date(asof)==now.date() and now.weekday()<5:need(now.time()>=dt.time(15),'daily session has not ended')
    if hasattr(main,'git'):
        for pinned in (f['d_asof_commit'],f['source_head']):
            need(bool(re.fullmatch('[a-f0-9]{40}',pinned)),'invalid source head')
            main.git('merge-base','--is-ancestor',pinned,main.head)
    with tempfile.TemporaryDirectory() as tmp:r=settle_body(f,asof,main,extra,Path(tmp))
    r['freeze_sha256']=sha(Path(path).read_bytes())
    key=sha(packed(r));return publish_once(Path(path).parent/'settlements'/(asof+'-'+key[:16]+'.json'),packed(r))

def cli():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='cmd',required=True)
    a=sub.add_parser('freeze')
    for k in ('model','folds','protocol','panel','audit','vintage','book'):a.add_argument('--'+k,type=Path,required=True)
    s=sub.add_parser('settle')
    for k in ('freeze','repo','cache','archive-repo','archive-cache'):s.add_argument('--'+k,type=Path,required=k in ('freeze','repo'))
    for k in ('asof','head','archive-head'):s.add_argument('--'+k,required=k!='archive-head')
    a=p.parse_args()
    if a.cmd=='freeze':print(freeze(a.model,a.folds,a.protocol,a.panel,a.audit,a.vintage,a.book))
    else:
        need(bool(a.archive_head)==bool(a.archive_repo),'specify archive repo and its revision together')
        print(settle(a.freeze,a.asof,Snapshot(a.repo,a.head,a.cache),Snapshot(a.archive_repo,a.archive_head,a.archive_cache) if a.archive_head else None))
if __name__=='__main__':cli()
