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

def optional_rows(source, day, name, codes):
    """A missing or ambiguous optional observation stays unknown for that code."""
    key=rawkey(day,name)
    if key not in source.index:return {}
    out={}
    for r in records(source.read(key)):
        code=r.get('ts_code')
        if code in codes and r.get('trade_date')==day:
            out[code]=None if code in out else r
    return {c:r for c,r in out.items() if r is not None}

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

def candidates(main,archive,d,live_pins=None,*,research=None,extensions=False):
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
    if research is not None:
        # All observations in this block are from the frozen D checkout.
        industry_obs=[]
        groups={'observed':0,'up':0,'flat':0,'down':0}
        for c,r in q.items():
            ref=p.pos(r.get('pre_close'))
            if p.MAIN_CODE.fullmatch(c) and basic.get(c,{}).get('market')=='主板' and ref and p.valid_bar(r):
                delta=p.cents(r['close'])-p.cents(ref)
                if extensions:industry_obs.append((basic[c].get('industry'),float(r['close'])/ref-1))
                groups['observed']+=1;groups['up' if delta>0 else 'down' if delta<0 else 'flat']+=1
        if extensions:
            from . import quant_features as quant
            sectors=quant.industry_context(industry_obs,(basic[c].get('industry') for c in selected))
            research['quant_contract']=quant.VERSION
            # The two pinned Git trees also preserve evidence for stocks from earlier pools.
            # Count files visible in the trees, without implying minute continuity or fills.
            main_prefix=f'data/raw/{d[:4]}/{d}/minute/1min/'
            archive_prefix=f'{PREFIX}/sessions/{d}/minute/1min/'
            research['session_evidence']=dict(session=d,main_sha=main.head,archive_sha=archive.head,
                main_minute_dir=main_prefix,archive_minute_dir=archive_prefix,
                main_minute_files=sum(k.startswith(main_prefix) and k.endswith('.csv') for k in main.index),
                archive_minute_files=sum(k.startswith(archive_prefix) and k.endswith('.csv') for k in archive.index),
                daily_blob=main.index.get(rawkey(d,'daily')),limit_blob=main.index.get(rawkey(d,'stk_limit')))
        research.update(market_main_board=groups, input_blobs={k:main.index.get(k) for k in
            [*(rawkey(d,n) for n in ('daily','stk_limit','stock_basic','daily_basic','limit_list_d','stk_auction','intraday_features')),
             rawkey(prev,'daily'),rawkey(prev,'stk_limit')]},history_pins={})
    if not selected:return [],rec
    dtl=daily(read_raw(d,'limit_list_d',False) or b'',d,selected); db=daily(read_raw(d,'daily_basic',False) or b'',d,selected)
    # Match the historical feature contract. Unexplained weekday gaps reset indicator windows.
    session=[d]
    for past in reversed(dates[:-1]):
        if p._next([past,session[0]],past,False)!=session[0] or len(session)>=120:break
        session.insert(0,past)
    if research is not None:
        research['history_pins']={k:pins.get(k) for k in session if k!=d}
    hist={c:[] for c in selected}
    for day in session:
        qs=q if day==d else daily(historical_daily(main,day,pins),day,selected)
        for c in selected:
            if c not in qs:continue
            r=qs[c];ref,_=p.reference(r)
            hist[c].append(dict(ts_code=c,trade_date=day,open=r.get('open'),high=r.get('high'),low=r.get('low'),close=r.get('close'),pre_close=ref,vol=r.get('vol'),amount=r.get('amount')))
    if research is not None:
        auction=optional_rows(main,d,'stk_auction',selected)
        intraday=optional_rows(main,d,'intraday_features',selected)
    vt=sum(p.pos(q[c].get('vol')) or 0 for c in selected)
    at=sum(p.pos(q[c].get('amount')) for c in selected) if all(p.pos(q[c].get('amount')) for c in selected) else None
    rows=[]
    for c in sorted(selected):
        z=dtl.get(c,{})
        if z.get('limit_type')!='U' or (z.get('close') and p.cents(z['close'])!=p.cents(q[c]['close'])):z={}
        tech=compute_dclose(hist[c],d,ts_code=c,pool_vol=vt,pool_amount=at,sessions=session)
        f=p.make_f(q[c],p.reference(q[c])[0],z,db.get(c,{}),tech)
        row=dict(date=d,ts_code=c,name=basic[c]['name'],f=f)
        if research is not None:
            minute=intraday.get(c,{})
            if minute.get('minute_freq')!='1min' or minute.get('has_minute_data')!='1' or not p.pos(minute.get('minute_rows')):
                minute={}
            row['context']=dict(industry=basic[c].get('industry') or None,
                auction={k:p.pos(auction.get(c,{}).get(k)) for k in ('price','vol','amount')},
                intraday={k:p.num(minute.get(k)) for k in ('minute_rows','limit_touch_count','open_board_count',
                    'reseal_count','reseal_minutes_avg','intraday_vwap','late_volume_ratio','late_price_change_pct','late_limit_hold_minutes')},
                **{k:tech[k] for k in ('open','high','low','close','pre_close','vol','amount','vol_share','amount_share',
                    'ma5','ma10','ma20','ma30','ma60','kdj_k','kdj_d','history_bars','price_bars','kdj_bars')},
                **{k:p.num(db.get(c,{}).get(k)) for k in ('total_mv','float_mv','turnover_rate_f','volume_ratio')})
            if extensions:
                if row['context']['float_mv'] is None:
                    row['context']['float_mv']=p.num(db.get(c,{}).get('circ_mv'))
                extra=quant.window_features(hist[c],session)
                extra.update(sectors.get(basic[c].get('industry'),{}))
                extra.update({key:p.num(db.get(c,{}).get(key)) for key in
                              ('pe_ttm','pb','ps_ttm','total_share','float_share','free_share','dv_ttm')})
                row['context']['research_v1']=extra
        rows.append(row)
    return rows,rec
