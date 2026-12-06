"""Read-only, D-close features from pinned commits of the sole upstream repository."""
from __future__ import annotations
import csv, datetime as dt, hashlib, io, json, math, re, subprocess
from pathlib import Path
from zoneinfo import ZoneInfo
from scripts import build_source_rank_panel as p
from scripts.dclose_technicals import compute_dclose

REPO='njedu2023-prog/a-share-top3-data'
PREFIX='data/dc30_exit_archive'
BJ=ZoneInfo('Asia/Shanghai')
class Incomplete(ValueError): pass

def require(test,message):
    if not test: raise Incomplete(message)

def git(repo,*args):
    return subprocess.check_output(['git','-C',str(repo),*args],stderr=subprocess.DEVNULL)

class Source:
    """Commit-constrained reader; reject missing/changed working files, including archive JSON."""
    def __init__(self,path):
        self.path=Path(path); self.head=git(path,'rev-parse','HEAD').decode().strip()
        url=git(path,'remote','get-url','origin').decode().strip().removesuffix('.git')
        require(url=='https://github.com/'+REPO and re.fullmatch('[a-f0-9]{40}',self.head),'非指定上游版本')
        self.index={}
        for x in git(path,'ls-tree','-rz','HEAD','data/raw',PREFIX).split(b'\0'):
            if not x: continue
            meta,k=x.split(b'\t',1);mode,kind,oid=meta.split()
            if kind==b'blob' and mode in (b'100644',b'100755'):self.index[k.decode()]=oid.decode()
    def read(self,key):
        if key not in self.index:return None
        f=self.path/key
        require(f.is_file() and not f.is_symlink(),f'上游文件未检出 {key}')
        payload=f.read_bytes()
        require(hashlib.sha1(b'blob '+str(len(payload)).encode()+b'\0'+payload).hexdigest()==self.index[key],f'上游文件校验失败 {key}')
        return payload
    def record(self,kind,d):
        b=self.read(f'{PREFIX}/{kind}/{d}.json');return json.loads(b) if b else None

def cal(archive):
    flags={}; windows={}
    for name in sorted(archive.index):
        m=re.fullmatch(PREFIX+r'/calendar/(\d{8})\.json',name)
        if not m:continue
        d=m[1]; j=archive.record('calendar',d)
        require(j.get('D')==d and j.get('exchange')=='SSE' and j.get('provider')=='trade_cal','交易日历元数据不符')
        prev=None; opens=[]
        for v in j['days']:
            s=v['cal_date']; z=dt.datetime.strptime(s,'%Y%m%d').date()
            require((prev is None and s==d) or (prev is not None and z==prev+dt.timedelta(days=1)),'交易日历不连续')
            key=str(v['is_open']);require(key in ('0','1'),'未知开市标记');flag=key=='1'
            require(s not in flags or flags[s]==flag,'交易日历冲突');flags[s]=flag;prev=z
            if flag:opens.append(s)
        require(len(opens)>=3 and opens[:3]==[d,j['T'],j['U']],'交易日历 T/U 不符')
        windows[d]=(j['T'],j['U'])
    return flags,windows

def target(now,flags):
    now=now.astimezone(BJ); day=now.date()
    if now.time()<dt.time(15):day-=dt.timedelta(days=1)
    while flags.get(day.strftime('%Y%m%d'),day.weekday()<5) is False:day-=dt.timedelta(days=1)
    return day.strftime('%Y%m%d')

def rawkey(d,n):return f'data/raw/{d[:4]}/{d}/{n}.csv'
def records(b):return csv.DictReader(io.StringIO(b.decode('utf-8-sig')))
def daily(b,d,codes=None):
    out={}
    for r in records(b):
        c=r.get('ts_code')
        if r.get('trade_date')!=d or not c or (codes is not None and c not in codes):continue
        require(c not in out,'重复行情记录 '+d+' '+c);out[c]=r
    return out

def historical_daily(main,day,pins):
    # No retrospective addition of a formerly missing bar into the fitted indicator window.
    proof=pins.get(day) or {}
    oid=proof.get('blob');key=rawkey(day,'daily')
    if not oid:return b''
    ref=proof.get('ref')
    require(re.fullmatch('[a-f0-9]{40}',oid) and re.fullmatch('[a-f0-9]{40}',ref),'历史凭证格式无效')
    if main.index.get(key)==oid:return main.read(key)
    # Historical blob is verified against the precommitted evidence manifest.
    from urllib.request import urlopen
    with urlopen(f'https://raw.githubusercontent.com/{REPO}/{ref}/{key}',timeout=30) as response:b=response.read()
    require(hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()==oid,'历史版本校验失败')
    return b

def candidates(main,archive,d,live_pins=None):
    """D-only roster is attested by the upstream archive and its primary input checksums."""
    rec=archive.record('pools',d)
    require(rec and rec.get('D')==d and rec.get('complete') is True and rec.get('unresolved')==[], '当日首板池尚未核实完整')
    proofs=rec.get('input_hashes',{});prevs=sorted(k for k in proofs if k<d)
    require(len(prevs)==1 and {'daily','stk_limit','stock_basic'}<=proofs.get(d,{}).keys() and
            {'daily','stk_limit'}<=proofs[prevs[0]].keys(),'上游缺少核池凭证')
    seed=json.loads((Path(__file__).parent/'artifacts/daily-history.json').read_bytes())
    pins={**seed['days'],**(live_pins or {})};prev=prevs[0]; selected=set(rec['codes']);require(len(selected)==len(rec['codes']),'候选代码重复')
    def read_raw(day,n,required=True):
        key=rawkey(day,n); b=main.read(key)
        if required:require(b is not None,'上游缺少 '+key)
        if n in proofs.get(day,{}): require(b and hashlib.sha256(b).hexdigest()==proofs[day][n],'核池输入版本不同 '+key)
        return b
    dates=sorted(k.split('/')[3] for k in main.index if k.endswith('/daily.csv') and k.startswith('data/raw/') and k.split('/')[3]<=d)
    require(len(dates)>=2 and dates[-2:]==[prev,d],'前后交易日行情不齐')
    q=daily(read_raw(d,'daily'),d); lim=daily(read_raw(d,'stk_limit'),d)
    pq=daily(read_raw(prev,'daily'),prev); pl=daily(read_raw(prev,'stk_limit'),prev)
    basic={}
    for r in records(read_raw(d,'stock_basic')):
        code=r.get('ts_code');require(code and code not in basic,'基础证券列表有重复');basic[code]=r
    # Roster generation is independent upstream; also validate each member's D/P using the training definition.
    for c in selected:
        b=basic.get(c,{});r=q.get(c,{}); cap=lim.get(c,{});ref,_=p.reference(r)
        require(p.MAIN_CODE.fullmatch(c) and b.get('market')=='主板' and p.regular_name(b.get('name')) and
                p.ipo_state(b.get('list_date'),d,dates)=='seasoned' and p.valid_bar(r) and ref and
                p.normal_limits(ref,cap) and p.cents(r['close'])==p.cents(cap['up_limit']) and
                p.prior_class(c,b['list_date'],prev,pq.get(c),pl.get(c),dates)=='open','上游首板资格与训练定义不符 '+c)
    if not selected:return [],rec
    dtl=daily(read_raw(d,'limit_list_d',False) or b'',d,selected); db=daily(read_raw(d,'daily_basic',False) or b'',d,selected)
    # Match the historical feature contract. Unexplained weekday gaps reset indicator windows.
    session=[d]
    for past in reversed(dates[:-1]):
        if p._next([past,session[0]],past,False)!=session[0] or len(session)>=120:break
        session.insert(0,past)
    hist={c:[] for c in selected}
    for day in session:
        qs=q if day==d else daily(historical_daily(main,day,pins),day,selected)
        for c in selected:
            if c not in qs:continue
            r=qs[c];ref,_=p.reference(r)
            hist[c].append(dict(ts_code=c,trade_date=day,open=r.get('open'),high=r.get('high'),low=r.get('low'),close=r.get('close'),pre_close=ref,vol=r.get('vol'),amount=r.get('amount')))
    vt=sum(p.pos(q[c].get('vol')) or 0 for c in selected)
    at=sum(p.pos(q[c].get('amount')) for c in selected) if all(p.pos(q[c].get('amount')) for c in selected) else None
    rows=[]
    for c in sorted(selected):
        z=dtl.get(c,{})
        if z.get('limit_type')!='U' or (z.get('close') and p.cents(z['close'])!=p.cents(q[c]['close'])):z={}
        tech=compute_dclose(hist[c],d,ts_code=c,pool_vol=vt,pool_amount=at,sessions=session)
        f=p.make_f(q[c],p.reference(q[c])[0],z,db.get(c,{}),tech)
        rows.append(dict(date=d,ts_code=c,name=basic[c]['name'],f=f))
    return rows,rec
