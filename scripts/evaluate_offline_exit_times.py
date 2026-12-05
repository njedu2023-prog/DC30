"""Five-year DC30 T+1 exit clock comparison, from a frozen, locally built seat panel.
Return values and changes are FRACTIONS of nominal, net of fees; zero is a confirmed nonfill.
Name dates by the original D signal. Input clock marks have already implemented execution rules.
"""
import argparse
import collections
import gzip
import hashlib
import json
from pathlib import Path
import re

import numpy as np


GROUPS=('top2','rank1','rank2')
DEFAULT_DIR=Path(__file__).resolve().parents[1]/'研究结果'/'DC30五年退出时点-20261204'
SESSION=re.compile(r'^[0-2]\d:[0-5]\d$')


def read_panel(path,asof):
    groups=collections.defaultdict(dict)
    op=gzip.open if str(path).endswith('.gz') else open
    same=None
    with op(path,'rt',encoding='utf8') as stream:
        for line in stream:
            r=json.loads(line)
            d=str(r['D']);rank=int(r['rank']);T=r['T'];U=r['U'];fill=r['filled']
            if not re.fullmatch(r'\d{8}',d) or d>asof or rank not in (1,2) or rank in groups[d]:raise ValueError('invalid/duplicate date/rank '+d)
            if not any(fill is v for v in (True,False,None)):raise ValueError('invalid fill '+d)
            vals=r['returns'];eds=r['exit_dates']
            if same is None:same=sorted(vals)
            if sorted(vals)!=same or set(vals)!=set(eds) or any(not SESSION.fullmatch(c) for c in vals):raise ValueError('inconsistent clock set '+d)
            money=[];known=[]
            for c in same:
                ret=vals[c];ex=eds[c]
                if ret is None:
                    if fill is False:raise ValueError('confirmed nonfill must have zero nominal return '+d+c)
                    if ex is not None:raise ValueError('known date without realized net '+d+c)
                    money.append(np.nan);known.append(99999999);continue
                if type(ret) not in (int,float) or not np.isfinite(ret) or ret < -1 or fill is None:raise ValueError('invalid realized net '+d+c)
                if fill is False:
                    if ret!=0 or not T or T<=d or (ex is not None and ex!=T):raise ValueError('invalid nonfill '+d+c)
                    ex=T
                if fill is True and (not T or not U or T<=d or U<=T or not ex or ex<U):raise ValueError('invalid fill/sell chronology '+d+c)
                if not re.fullmatch(r'\d{8}',str(ex)):raise ValueError('invalid knowledge date '+d+c)
                money.append(ret);known.append(int(ex))
            groups[d][rank]=(r['code'],fill,money,known,U)
    if same is None or '10:00' not in same:raise ValueError('missing 10:00 baseline')
    ds=sorted(groups);rows=[];ks=[];fills=[];us=[]
    for d in ds:
        if sorted(groups[d])!=[1,2] or groups[d][1][0]==groups[d][2][0] or groups[d][1][4]!=groups[d][2][4]:raise ValueError('incomplete two-seat schedule '+d)
        rr=[groups[d][k] for k in (1,2)];rows.append([x[2] for x in rr]);ks.append([x[3] for x in rr]);fills.append([x[1] is True for x in rr]);us.append(int(rr[0][4] or 99999999))
    return np.array(ds),same,np.asarray(rows),np.asarray(ks,dtype=np.int32),np.array(fills),np.array(us)


def stats(x):
    x=np.asarray(x,dtype=float);return {'days':len(x),'mean_net':float(np.mean(x)) if len(x) else None,'median_net':float(np.median(x)) if len(x) else None,
        'positive_fraction':float(np.mean(x>0)) if len(x) else None,'worst_net':float(np.min(x)) if len(x) else None}


def best(X,mask,clocks):
    if not mask.any():return None
    ix=int(np.argmax(X[mask].mean(axis=0)))
    return {'clock':clocks[ix],'mean_net':float(X[mask,ix].mean()),'days':int(mask.sum())}


def intervals(x, mask, period, *, seed, repeats, block):
    """Circular moving blocks on the whole period calendar, retaining missing dates as zero weight."""
    a=np.where(mask[:,None],x,0.)[period];n=len(a);den=mask[period].astype(np.int32)
    if not den.sum():return [None]*x.shape[1]
    if not np.isfinite(a).all():raise ValueError('nonfinite included day')
    if not n or repeats<1 or block<1:raise ValueError('invalid bootstrap')
    b=min(block,n);q,rem=divmod(n,b)
    pref=np.vstack((np.zeros((1,a.shape[1])),np.cumsum(np.vstack((a,a)),axis=0)))
    count=np.r_[0,np.cumsum(np.r_[den,den])];rng=np.random.default_rng(seed);results=[]
    for off in range(0,repeats,200):
        Z=rng.integers(0,n,size=(min(200,repeats-off),q+bool(rem)));ix=Z[:,:q]
        sums=(pref[ix+b]-pref[ix]).sum(axis=1);w=(count[ix+b]-count[ix]).sum(axis=1)
        if rem:
            tail=Z[:,-1];sums+=pref[tail+rem]-pref[tail];w+=count[tail+rem]-count[tail]
        if (w>0).any():results.append(sums[w>0]/w[w>0,None])
    if not results:return [None]*x.shape[1]
    vals=np.concatenate(results);lo,hi=np.quantile(vals,[.025,.975],axis=0)
    return [{'low':float(a),'high':float(b),'valid_repeats':len(vals)} for a,b in zip(lo,hi)]


def simultaneous_grid(X,mask,clocks,ix,*,seed,repeats,block):
    """Approximate familywise two-sided 95% constant-width band for mean top2(clock)-mean top2(10:00)."""
    n=len(mask);b=min(n,block);q,rem=divmod(n,b);C=X.shape[1]
    vals=np.where(mask[:,None],X-X[:,[ix]],0.);avg=vals.sum(axis=0)/mask.sum()
    pre=np.vstack((np.zeros((1,C)),np.cumsum(np.vstack((vals,vals)),axis=0)));ct=np.r_[0,np.cumsum(np.r_[mask,mask])]
    starts=np.arange(n);bsum=pre[starts+b]-pre[starts];bcnt=ct[starts+b]-ct[starts]
    if rem:tsum=pre[starts+rem]-pre[starts];tcnt=ct[starts+rem]-ct[starts]
    rng=np.random.default_rng(seed);sup=[]
    for off in range(0,repeats,64):
        z=rng.integers(0,n,size=(min(64,repeats-off),q+bool(rem)));zz=z[:,:q];s=bsum[zz].sum(axis=1);w=bcnt[zz].sum(axis=1)
        if rem:s+=tsum[z[:,-1]];w+=tcnt[z[:,-1]]
        if (w>0).any():sup.extend(np.abs(s[w>0]/w[w>0,None]-avg).max(axis=1).tolist())
    band=float(np.quantile(sup,.95));winner=int(np.argmax(X[mask].mean(axis=0)))
    return {'benchmark':clocks[ix],'family':'combined top2, all fixed clocks vs 10:00',
            'width_fraction':band,'observed_best':clocks[winner],'best_delta':float(avg[winner]),
            'best_delta_band':[float(avg[winner]-band),float(avg[winner]+band)] if winner!=ix else [0.,0.],
            'clocks_whose_lower_band_exceeds_zero':[clocks[i] for i,v in enumerate(avg) if v>band],
            'valid_repeats':len(sup),'method':'全样本探索性时点比较。对所有候选共同做每日成对的循环分块自助抽样，中心化后取各时点绝对偏差的最大值，以95%分位构造同时区间。仅校正本次前二共用的固定时点网格。'}

def summarize_policy(v,base,mask,period,seed,repeats,block):
    use=mask&period;diff=v-base
    ci=intervals(np.stack((diff,v),axis=1),mask,period,seed=seed,repeats=repeats,block=block)
    return {'selected':stats(v[use]),'baseline_10':stats(base[use]),'paired_delta':stats(diff[use]),
            'delta_ci95':ci[0],'selected_mean_ci95':ci[1],
            'beats_baseline_days':int((diff[use]>1e-12).sum()),'ties_baseline_days':int((np.abs(diff[use])<=1e-12).sum())}


def evaluate(ds,clocks,raw,known,fill,us,*,asof='20261204',seed=20261206,repeats=5000,block=20):
    days=ds.astype(np.int32);years=np.array([d[:4] for d in ds]);ys=sorted(set(years));ix=clocks.index('10:00')
    common=np.isfinite(raw).all(axis=(1,2))&(known.max(axis=(1,2))<=int(asof))&(us<=int(asof))
    if not common.any():raise ValueError('no jointly mature days across all clocks; inspect panel')
    latest_known=known.max(axis=(1,2));X={'rank1':raw[:,0,:],'rank2':raw[:,1,:],'top2':raw.mean(axis=1)}
    def winners(mask):
        return {g:best(X[g],mask,clocks) for g in GROUPS}
    def split(period,threshold):
        return period&common&(latest_known<threshold)
    def picked(W):
        choices=[clocks.index(W[g]['clock']) for g in GROUPS];return {
            g:X[g][:,c] for g,c in zip(GROUPS,choices)}|{'separate_rank_times':(X['rank1'][:,choices[1]]+X['rank2'][:,choices[2]])/2}
    def apply(W,period):
        base=lambda g:X[g if g!='separate_rank_times' else 'top2'][:,ix]
        return {g:summarize_policy(v,base(g),common,period,seed,repeats,block) for g,v in picked(W).items()}
    def year(s):return years==s
    stats_all={};full=winners(common)
    yr_winners={y:winners(common&year(y)) for y in ys}
    for k,c in enumerate(clocks):
        dmask=np.isfinite(raw[:,:,[ix,k]]).all(axis=(1,2))&(known[:,:,[ix,k]].max(axis=(1,2))<=int(asof))&(us<=int(asof))
        point={}
        for g in GROUPS:
            v=X[g][:,k];base=X[g][:,ix]
            eligible_fill=(np.ones(len(ds),dtype=bool) if g=='top2' else fill[:,0 if g=='rank1' else 1])
            sf=common&eligible_fill
            point[g]=dict(mean_net=float(v[common].mean()),median_net=float(np.median(v[common])),win_all_nominal=float((v[common]>0).mean()),
              delta_10=float((v[common]-base[common]).mean()),pairwise_10_days=int(dmask.sum()),
              pairwise_delta_10=float((v[dmask]-base[dmask]).mean()),annual={y:float(v[common&year(y)].mean()) for y in ys if (common&year(y)).any()})
            trades=(raw[:,:,k][common][fill[common]] if g=='top2' else v[sf])
            point[g]['closed_trades']=len(trades);point[g]['mean_closed_trade']=float(trades.mean()) if len(trades) else None
            point[g]['positive_closed_trades']=float(np.mean(trades>0)) if len(trades) else None
        stats_all[c]=point
    hold=(years>='2025');train=(years<='2024')
    if not hold.any() or not train.any():raise ValueError('fixed holdout requires both 2022–24 and 2025 onward')
    threshold=int(ds[hold][0]);use=split(train,threshold);W=winners(use)
    if any(not w for w in W.values()):raise ValueError('no fully known training days before held-out boundary')
    fixed_out={'test_start_D':str(ds[hold][0]),'test_end_D':str(ds[hold][-1]),'training_start_D':str(ds[use][0]),'training_last_used_D':str(ds[use][-1]),
       'last_known_used_in_train':str(latest_known[use].max()),'train_eligible_days':int(use.sum()),'excluded_at_split':int((common&train&~use).sum()),
       'winners_selected_in_train':W,'test_policies':apply(W,hold),
       'year_specific_same_locked_policies':{y:apply(W,year(y)) for y in ys if y>='2025'}}
    expand={};pol={g:np.full(len(ds),np.nan) for g in list(GROUPS)+['separate_rank_times']};period=np.zeros(len(ds),dtype=bool)
    for y in ys[1:]:
        te=year(y);tr=split(years<y,int(ds[te][0]));w=winners(tr)
        if any(not m for m in w.values()):continue
        expand[y]={'training_days':int(tr.sum()),'last_train_D':str(ds[tr][-1]),'last_train_known':str(latest_known[tr].max()),
                  'choices':w,'test':apply(w,te)}
        for g,v in picked(w).items():pol[g][te]=v[te]
        period|=te
    forward={g:summarize_policy(v,X[g if g!='separate_rank_times' else 'top2'][:,ix],period&common,period,seed,repeats,block) for g,v in pol.items()}
    # The full-sample search has many comparisons. Only a pre-held-out clock has a valid pointwise test interpretation.
    return dict(schema='dc30.time_exit_evaluation.v1',signal_window=[str(ds[0]),str(ds[-1])],scored_days=len(ds),
      matured_common_days=int(common.sum()),excluded_days=[str(d) for d in ds[~common]],asof=asof,
      clocks=clocks,nominal_seats_each_day=2,annual_common_days={y:int((common&year(y)).sum()) for y in ys},
      contract={'formation':'D 日按原盈利榜冻结盈1、盈2，任何卖出时点均不重排。收益和差值以小数表示，0.01 等于1个百分点。',
        'sample':'每个信号日两席、所有时点均已到期且有净收益才进入共同样本。已证未买为零，有仓无法核实退出为空。两席等权；盈1、盈2亦使用完全相同的信号日。',
        'criterion':'最大化全部共同信号日的等额席位平均已扣费收益。比较全精度数值，完全并列取时间最早。账户复利及回撤另算。',
        'selection':'每次提前选时点仅使用所有策略的退出已知日严格早于测试首个D的训练记录。2025和2026作为固定规则的时间留出样本。检验时将可辨结果归至原信号D。',
        'bootstrap':f'对同日时点差在测试时段按连续{block}个D为块循环重抽{repeats}次，保留共同样本权重，固定种子{seed}。点位区间不覆盖全网格择优的数据窥探误差。',
        'return':'单笔已平仓均值与胜率剔除未成交；每日席位平均、按日正收益比例均包含明确未买的零收益。'},
      full_sample_winners=full,annual_hindsight_winners=yr_winners,all_clocks=stats_all,
      top2_grid_simultaneous_ci=simultaneous_grid(X['top2'],common,clocks,ix,seed=seed,repeats=repeats,block=block),
      best_full_interior={g:best(X[g][:,[c not in ('09:25','15:00') for c in clocks]],common,[c for c in clocks if c not in ('09:25','15:00')]) for g in GROUPS} if any(c not in ('09:25','15:00') for c in clocks) else {},
      fixed_holdout=fixed_out,expanding_yearly=expand,expanding_oos=forward)


def run(path,out,**kw):
    ds,clocks,x,k,fill,u=read_panel(path,kw['asof']);result=evaluate(ds,clocks,x,k,fill,u,**kw)
    result['input_sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
    out.parent.mkdir(exist_ok=True,parents=True);tmp=out.with_suffix('.partial');tmp.write_text(json.dumps(result,ensure_ascii=False,allow_nan=False,separators=(',',':'))+'\n',encoding='utf8');tmp.replace(out)
    ranked=sorted(clocks,key=lambda c:-result['all_clocks'][c]['top2']['mean_net'])
    order={clock:i+1 for i,clock in enumerate(ranked)}
    md=['# 固定退出时间逐项比较','','同一批到期信号日，每天为盈1、盈2各安排一个等额席位。已确认未买入按零收益计算。下表按退出时刻排列。','','| 退出时刻 | 前二平均净收益排名 | 盈1平均净收益 | 盈2平均净收益 | 前二平均净收益 | 前二相对10点（百分点） | 成交单笔胜率（前二合计） |','|---|---:|---:|---:|---:|---:|---:|']
    for c in clocks:
        v=result['all_clocks'][c]
        wr=v['top2']['positive_closed_trades']
        md.append(f"| {c} | {order[c]} | {v['rank1']['mean_net']:+.4%} | {v['rank2']['mean_net']:+.4%} | {v['top2']['mean_net']:+.4%} | {100*v['top2']['delta_10']:+.4f} | {wr:.2%} |" if wr is not None else f"| {c} | {order[c]} | — | — | — | — | — |")
    out.with_name(out.stem+'-clocks.md').write_text('\n'.join(md)+'\n',encoding='utf8')
    print(out,'common days',result['matured_common_days'],'winners',result['full_sample_winners'],'holdout',result['fixed_holdout']['winners_selected_in_train'],flush=True)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--panel',type=Path);p.add_argument('--out',type=Path)
    p.add_argument('--asof',default='20261204');p.add_argument('--repeats',type=int,default=5000);p.add_argument('--block',type=int,default=20);p.add_argument('--seed',type=int,default=20261206)
    a=p.parse_args();paths=([a.panel] if a.panel else [DEFAULT_DIR/n/'exit-panel.jsonl.gz' for n in ('primary','complete')])
    for path in paths:run(path,a.out or path.parent/'evaluation.json',asof=a.asof,seed=a.seed,repeats=a.repeats,block=a.block)


if __name__=='__main__':main()
