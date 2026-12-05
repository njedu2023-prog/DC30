"""Join the frozen monthly DC30 full rankings to two local retrospective execution policies."""
import argparse,collections,csv,gzip,hashlib,io,json,math,statistics,zipfile
from pathlib import Path
import numpy as np
from threadpoolctl import threadpool_limits
try:
    from . import compare_source_rankers as model
except ImportError:
    import compare_source_rankers as model

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'研究结果/DC30补齐数据重训-20261204/retrained'
OUT=ROOT/'研究结果/DC30逐日全排名-20261204'
ASOF='20261204'
KEYS=('10','13')

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def readj(p):return json.loads(p.read_bytes())
def jl(p):
    with gzip.open(p,'rt',encoding='utf-8') as f:
        for line in f:yield json.loads(line)
def savej(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf8')
def avg(x):return statistics.fmean(x) if x else None
def must(q,msg):
    if not q:raise ValueError(str(msg))
def indexed(rows,k):
    z={}
    for r in rows:
        v=k(r);must(v not in z,('duplicate key',v));z[v]=r
    return z

def stat(g,k):
    vs=[r['n'+k] for r in g if r['n'+k] is not None]
    w=[r['n'+k] for r in g if r['filled'] is True and r['n'+k] is not None]
    wins=sum(v>0 for v in w)
    return dict(candidates=len(g),known=len(vs),closed=len(w),cash=sum(r['filled'] is False for r in g),
      delayed=sum(r['s'+k]=='顺延平仓' for r in g),unknown=len(g)-len(vs),wins=wins,
      win_rate=wins/len(w) if w else None,closed_mean=avg(w),median=statistics.median(w) if w else None,
      worst=min(w,default=None),best=max(w,default=None),seat_mean=avg(vs))
def both(g):return {n:stat(g,n) for n in KEYS}
def status(fill,net,ex,U,T,origin,asof):
    if fill is False:
        must(net==0 and ex is None and origin in ('T_OPEN_LIMIT_UP','T_CONFIRMED_SUSPENSION'),('nonfill',origin,net,ex))
        return '开盘涨停未买' if origin=='T_OPEN_LIMIT_UP' else '停牌未买'
    if net is not None:
        must(fill is True and ex and U<=ex<=asof and math.isfinite(net) and net>=-1,('invalid realized',U,ex,net))
        return '已平仓' if ex==U else '顺延平仓'
    must(ex is None,('exit without return',ex))
    if T>asof:return '待买入'
    if fill is True and U>asof:return '持仓待退出'
    return '未核实'

def csv_bytes(header,rows):
    f=io.StringIO(newline='');w=csv.writer(f);w.writerow(header);w.writerows(rows);return f.getvalue().encode('utf-8-sig')
def frac(v):return None if v is None else f'{100*v:.7f}'  # numeric percent, header explicitly states %
def output_zip(out,rows,dates,rank_summary,daily):
    detail=['信号日D','买入日T','计划退出日T+1','盈利排名','全池数','代码','简称','D日盈利模型分数（未经校准）','10点状态','10点实际退出日','10点扣费收益（%）','13点01状态','13点01实际退出日','13点01扣费收益（%）']
    d=(list(r[k] for k in ('D','T','U','rank','pool','code','name','score','s10','e10'))+[frac(r['n10']),r['s13'],r['e13'],frac(r['n13'])] for r in rows)
    stats=['候选','已平仓','盈利笔数','成交胜率（%）','平仓均净（%）','平仓中位净（%）','最差单笔（%）','未买','收益未知','已知席位均净（%）']
    def data_flat(x):return [x['candidates'],x['closed'],x['wins'],frac(x['win_rate']),frac(x['closed_mean']),frac(x['median']),frac(x['worst']),x['cash'],x['unknown'],frac(x['seat_mean'])]
    byday={d['D']:d for d in daily}; ds=[]
    for info in dates:
        key=info['D'];rec=byday.get(key)
        ds.append([key,info['state'],info['n']]+([rec[k][q] if q!='all_seats_net' else frac(rec[k][q]) for k in KEYS for q in ('known','closed','cash','unknown','all_seats_net')] if rec else [None]*10))
    with zipfile.ZipFile(out/'五年逐日与分名次明细.zip','w',compression=zipfile.ZIP_DEFLATED) as z:
        def add(name,raw):
            i=zipfile.ZipInfo(name,date_time=(2026,12,6,0,0,0));i.compress_type=zipfile.ZIP_DEFLATED;z.writestr(i,raw)
        add('逐日逐股双卖点.csv',csv_bytes(detail,d))
        add('所有名次统计.csv',csv_bytes(['盈利排名']+[c+q for c in ['10点','13点01'] for q in stats],([i]+data_flat(v['10'])+data_flat(v['13']) for i,v in rank_summary.items())))
        add('逐日全池收益.csv',csv_bytes(['信号日D','历史状态','候选数']+[c+q for c in ['10点','13点01'] for q in ['收益已知','已平仓','留现金','收益未知','全池等额净收益（%）']],ds))
        add('说明.txt',('官方开盘价模拟买入，往返成本为买入名义金额的0.45%。日期为A股交易日。保持D日盈利榜原顺序；模型分数只用于排序。未买=留现金，收益0；未知、待到期=留空。平仓统计排除未买、未结；已知席位均净包括明确未买的0。单日全池等额收益只在当日全池结果都已知时列示。文件中的收益及胜率数字为百分数，例如 -0.5 表示 -0.5%。高名次出现天数随全池大小变化。所有数据均为回测模拟。').encode('utf-8-sig'))

def build(a):
    sm=readj(a.model/'backtest.json'); fpath=a.model/'features.jsonl.gz';rpath=a.model/'full-rankings.jsonl.gz';wpath=a.model/'monthly-weights.json'
    for p,k in [(fpath,'features_sha256'),(rpath,'rank_file_sha256'),(a.outcomes,'outcomes_sha256')]:must(sha(p)==sm[k],('frozen input changed',str(p)))
    folds=readj(wpath);fby=collections.defaultdict(list);o=indexed(jl(a.outcomes),lambda r:(r['date'],r['ts_code']))
    for f in jl(fpath):fby[f['date']].append(f)
    rank=indexed(jl(rpath),lambda r:r['D']);keyset={(d,c) for d,v in rank.items() for c in v['profit']}
    af={} if a.baseline_preview else indexed(jl(a.afternoon),lambda r:(r['D'],r['code']))
    if not a.baseline_preview:must(af.keys()==keyset,'different afternoon sample')
    if a.baseline_preview and a.out.resolve()==OUT.resolve():raise ValueError('use separate output for preview')
    rows=[];dates=[];day_stats=[];byg=collections.defaultdict(list);yearly=collections.defaultdict(list)
    for d,fs in sorted(fby.items()):
        n=len(fs);state='已出榜' if d in rank else '预热未排名'
        dates.append(dict(D=d,state=state,n=n))
        if state=='预热未排名':must(d in sm['warmup_dates'],'unexpected missing day');continue
        fs=sorted(fs,key=lambda r:r['ts_code']);names={r['ts_code']:r['name'] for r in fs}; rs=rank[d]
        must(set(names)==set(rs['profit'])==set(rs['promotion']) and len(rs['profit'])==len(rs['promotion'])==n==len(names),('incomplete roster',d))
        models=folds[d[:6]];par=models['training'];must(all(par[k]['last_known']<models['start']<=d for k in ('tech_10','fill')),'lookahead')
        x=model.design(fs,{d:list(range(n))});vals=np.clip(model.pred(par['fill']['params'],x),.001,.999)*model.pred(par['tech_10']['params'],x)
        sc={f['ts_code']:float(v) for f,v in zip(fs,vals)};must(sorted(sc,key=lambda c:(-sc[c],c))==rs['profit'],('reconstructed scores do not match historical ranking',d))
        pr={c:i for i,c in enumerate(rs['promotion'],1)};day=[]
        for i,c in enumerate(rs['profit'],1):
            orig=o[d,c];e=orig['outcome'];T,U,fi=e['T'],e['U'],e['filled'];a0=af.get((d,c),{})
            if not a.baseline_preview:must((a0['T'],a0['U'])==(T,U) and a0['filled'] is fi,('entry or settlement dates differ',d,c))
            net=orig['eventual_slot_return'];ex=orig['eventual_exit_date']
            sn=status(fi,net,ex,U,T,e['status'],a.asof);nn=a0.get('net');ee=a0.get('exit_date')
            ss=status(fi,nn,ee,U,T,e['status'],a.asof) if not a.baseline_preview else '未核实'
            r=dict(D=d,T=T,U=U,rank=i,pool=n,code=c,name=names[c],promotion_rank=pr[c],score=sc[c],filled=fi,
                s10=sn,s13=ss,n10=net,n13=nn,e10=ex,e13=ee)
            rows.append(r);day.append(r);byg[i].append(r);yearly[d[:4]].append(r)
        b=both(day)
        for k in KEYS:
            b[k]['all_seats_net']=b[k]['seat_mean'] if not b[k]['unknown'] else None
            width=n//5
            for lbl,gg in [('top2',day[:2]),('front_fifth',day[:width]),('back_fifth',day[-width:] if width else [])]:
                b[k][lbl]=avg([r['n'+k] for r in gg]) if gg and all(r['n'+k] is not None for r in gg) else None
        day_stats.append(dict(D=d,**b))
    must(len(rows)==sm['scored_candidates'] and len(rank)==sm['scored_dates'],'scored totals')
    sums={i:both(g) for i,g in sorted(byg.items())};days=[x for x in day_stats if all(x[k]['unknown']==0 for k in KEYS)]
    pri=readj(a.clockcheck) if a.clockcheck else None
    if not a.baseline_preview and pri:
        verify={k:sum(r['n'+k] for r in rows if r['rank']<=2 and r['n'+k] is not None) for k in KEYS}
        for k,c in [('10','10:00'),('13','13:01')]:
            denom=sum(r['rank']<=2 and r['n'+k] is not None for r in rows)
            must(abs(verify[k]/denom-pri['all_clocks'][c]['top2']['mean_net'])<1e-10,('top two mismatch',k))
    for i in range(1,11):
        v=sums[i]['10']; ref=sm['realized_by_rank'][str(i)]
        must(v['closed']==ref['closed'] and abs(v['closed_mean']-ref['closed_mean'])<1e-12,('10:00 rank mismatch',i))
    bins={}
    for lo,hi in ((1,2),(3,10),(11,30),(31,100),(101,max(byg))):
        g=[r for i in range(lo,hi+1) for r in byg.get(i,[])];bins[f'{lo}–{hi}']=both(g)
    final=dict(asof=a.asof,requested=sm['requested_window'],scored=sm['scored_window'],all_signal_days=len(dates),scored_days=len(rank),records=len(rows),max_rank=max(byg),
        max_pool_dates=[d for d,r in rank.items() if len(r['profit'])==max(byg)],warmup_days=len(sm['warmup_dates']),warmup_candidates=sum(d['n'] for d in dates if d['state']=='预热未排名'),
        field_units='returns and win rates are fractions; score is only an uncalibrated sorting value',by_rank=sums,by_rank_band=bins,total=both(rows),
        equal_day=dict(complete_days=len(days),last_complete_D=days[-1]['D'] if days else None,
            **{k:avg([v[k]['all_seats_net'] for v in days]) for k in KEYS}),
        daily_rank_comparison={k:{m:avg([d[k][m] for d in days]) for m in ('top2','front_fifth','all_seats_net','back_fifth')} for k in KEYS},
        yearly={y:both(g) for y,g in sorted(yearly.items())},inputs={p.name:sha(p) for p in [fpath,rpath,wpath,a.outcomes]+([] if a.baseline_preview else [a.afternoon])})
    out=a.out;out.mkdir(parents=True,exist_ok=True);savej(out/'dates.json',dates);savej(out/'statistics.json',final);savej(out/'daily-statistics.json',day_stats)
    with (out/'rows.partial').open('wb') as raw,gzip.GzipFile(filename='',mode='wb',fileobj=raw,mtime=0) as g:
        for r in rows:g.write((json.dumps(r,ensure_ascii=False,allow_nan=False,separators=(',',':'))+'\n').encode())
    (out/'rows.partial').replace(out/'rows.jsonl.gz')
    if not a.baseline_preview:output_zip(out,rows,dates,sums,day_stats)
    print(len(rows),len(rank),max(byg),final['equal_day'],final['total'],flush=True)
if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--asof',default=ASOF);ap.add_argument('--baseline-preview',action='store_true')
    for n,d in [('out',OUT),('model',BASE),('outcomes',ROOT/'研究结果/DC30五年离线技术版-20261204/outcomes.jsonl.gz'),('afternoon',OUT/'afternoon/labels.jsonl.gz'),('clockcheck',ROOT/'研究结果/DC30五年退出时点-20261204/primary/evaluation.json')]:ap.add_argument('--'+n,type=Path,default=d)
    args=ap.parse_args()
    with threadpool_limits(limits=1):build(args)
