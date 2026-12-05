"""Generate a D-close human review of the full research cohort and explain one changed pick."""
import argparse, json
from collections import Counter
from pathlib import Path
import numpy as np
try:
    from . import compare_source_rankers as m
except ImportError:
    import compare_source_rankers as m


def group(f):
    if f.startswith('vol_ratio'):return '成交量相对历史'
    if f.startswith('amount_ratio'):return '成交额相对历史'
    if f.startswith('bias'):return '均线乖离'
    if f.startswith('macd_'):return 'MACD'
    if f=='kdj_j':return 'KDJ 的 J 值'
    if f in {'opens','first','last','seal_ratio'}:return '首封、末封、开板及封单'
    if f=='d_gap':return 'D 日开盘溢价'
    return '换手与成交额'


def explain(rows, model, i, j):
    # Exact symmetric decomposition of the difference in fill * conditional-return score.
    x=m.design(rows,{'D':list(range(len(rows)))});pred=m.pred(model,x)
    fi=rows[i]['fill_score'];fj=rows[j]['fill_score']
    terms=Counter()
    for c,b in zip(model['columns'],model['coef']):
        k='字段缺失情况' if c>=len(m.FEATURES) else group(m.FEATURES[c])
        terms[k]+=(fi+fj)/2*b*(x[i,c]-x[j,c])
    terms['预计可买性差异']+=(pred[i]+pred[j])/2*(fi-fj)
    delta=rows[i]['tech_10']-rows[j]['tech_10']
    if not np.isclose(sum(terms.values()),delta,rtol=1e-9,atol=1e-11):raise ValueError('contribution sum does not reconcile to score gap')
    return dict(terms)


def fmt(x,mode):
    if x is None:return '—'
    if mode=='mult':return f'{x:.2f}倍'
    if mode=='bias':return f'{100*x:+.1f}%'
    return f'{x:.1f}'


def render(latest,folds,events=None):
    rows=sorted(latest['rows'],key=lambda r:r['tech_10_rank'])
    n=latest['pool_size'];d=latest['D']
    event={}
    if events:
        ev=events['latest_fixed_event_order'];event={r['ts_code']:r['rank'] for r in ev['rows']}
        if ev['D']!=d or set(event)!={r['ts_code'] for r in rows} or sorted(event.values())!=list(range(1,n+1)):
            raise ValueError('event list does not match complete D cohort')
    if len(rows)!=n or len(set(r['ts_code'] for r in rows))!=n:raise ValueError('incomplete snapshot')
    for rank in ('base_10_rank','tech_10_rank','promotion_score_rank','tech_Uopen_rank'):
        if sorted(r[rank] for r in rows)!=list(range(1,n+1)):raise ValueError('not a full ranking')
    a=[q for q in rows if q['base_10_rank']<=2 and q['tech_10_rank']>2]
    b=[q for q in rows if q['tech_10_rank']<=2 and q['base_10_rank']>2]
    s=[f'# {d} 首板全池人工复核表','',f'同一批 {n} 只首板，按技术组的研究盈利名次展示。基线和技术组的买卖时点相同。晋级名次衡量次日收盘封板的相对强弱。“可买且封板”另计 T 开盘能买且收盘仍涨停的次序，供核对。该表供收盘后复核，分数没有校准成收益率，也没有券商成交确认。','']
    if a and b:
        ia=rows.index(sorted(a,key=lambda r:r['base_10_rank'])[0]);ib=rows.index(b[0]);old=rows[ia];new=rows[ib]
        t=explain(rows,folds[d[:6]]['training']['tech_10']['params'],ib,ia)
        up=[k for k in sorted(t,key=t.get,reverse=True) if t[k]>1e-10][:2]
        down=[k for k in sorted(t,key=t.get) if t[k]<-1e-10][:2]
        s+=[f'**前两名的一次换票。** {new["name"]}从基线第 {new["base_10_rank"]} 升至技术组第 {new["tech_10_rank"]}，{old["name"]}从第 {old["base_10_rank"]} 降至第 {old["tech_10_rank"]}。',
            f'在技术组内部比较这两只，模型分差对{new["name"]}最有利的因素为{"、".join(up) or "无"}；反方向的因素为{"、".join(down) or "无"}。这里按模型系数和两股当日横截面差异分解分差。它只解释名次，不能证明因果或单项胜率。','']
    s+=['| 技术组盈利名次 | 股票 | 代码 | 基线盈利名次 | 晋级名次 | 可买且封板 | 量 / 前5日均量 | 额 / 前5日均额 | MA5乖离 | KDJ·J |',
    '|---:|---|---|---:|---:|---:|---:|---:|---:|---:|']
    for r in rows:
        f=r['f'];s+=['| '+' | '.join(map(str,[r['tech_10_rank'],r['name'],r['ts_code'],r['base_10_rank'],r['promotion_score_rank'],event.get(r['ts_code'],'—'),fmt(f['vol_ratio5'],'mult'),fmt(f['amount_ratio5'],'mult'),fmt(f['bias5'],'bias'),fmt(f['kdj_j'],'j')]))+' |']
    return '\n'.join(s+['','表中破折号表示缺数据。相对量和额的历史均值均排除 D 日。模型实际使用的指标见[冻结数据](latest-research.json)。另附[全池成交额、五条均线、MACD 和 KDJ 看盘表](chart-review.md)。','',
      '**人工使用。** D 当晚先核对两榜与换票理由。T 开盘另记真实委托、成交价、股数及未成交原因。买入后按约定在下一个交易日 10:00 起记录首个可卖机会和实际退出。提前、延后或分批退出单列为人工结果。不能将它们倒填成模型收益。',''])


def chart_table(snapshot,ranked):
    bycode={r['ts_code']:r for r in snapshot['rows']}
    order=sorted(ranked['rows'],key=lambda r:r['tech_10_rank'])
    if set(bycode)!={r['ts_code'] for r in order} or snapshot['date']!=ranked['D']:raise ValueError('chart cohort does not match ranking')
    def f(x,n=2,scale=1.):
        return '—' if x is None else f'{x*scale:.{n}f}'
    out=[f'# {ranked["D"]} 人工看盘指标','',
        f'同一上游截至 D 日晚已经公开的日线，按研究盈利名次列出 {len(order)} 只。MA 和收盘价单位为元，成交量单位为万手，成交额单位为亿元。横线表示无法核实。历史补发文件若在 D 日已可见，可用于这份看盘表。它们没有回填到已冻结的研究权重或榜单。','',
        '| 盈利名次 | 股票 | 代码 | 收盘 | VOL 万手 | 成交额亿元 | MA5 | MA10 | MA20 | MA30 | MA60 |','|---:|---|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    for r in order:
        a=bycode[r['ts_code']]['technicals']
        out+=['| '+' | '.join([str(r['tech_10_rank']),r['name'],r['ts_code'],f(a['close']),f(a['vol'],2,.0001),f(a['amount'],2,.00001)]+[f(a['ma'+str(n)]) for n in [5,10,20,30,60]])+' |']
    out+=['','DIF、DEA 和 MACD 柱均除以收盘价，以百分数显示。KDJ 使用 9、3、3。大单净量缺少统一逐单分类，不展示估算值。','',
      '| 盈利名次 | 股票 | 量/前20日均量 | 额/前20日均额 | DIF % | DEA % | 柱 % | K | D | J |','|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    for r in order:
        a=bycode[r['ts_code']]['technicals']
        vals=[str(r['tech_10_rank']),r['name'],f(a['vol_ratio20']),f(a['amount_ratio20'])]+[f(a[k],2,100.) for k in ['macd_dif_pct','macd_dea_pct','macd_hist_pct']]+[f(a[k],1) for k in ['kdj_k','kdj_d','kdj_j']]
        out+=['| '+' | '.join(vals)+' |']
    return '\n'.join(out+['','[历史版本、交易日连续性证据和原始计算字段](chart-context.json)。',''])


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--dir',type=Path,required=True);a=p.parse_args();base=a.dir
    get=lambda f:json.loads((base/f).read_bytes())
    (base/'manual-review.md').write_text(render(get('latest-research.json'),get('folds.json'),get('buyable-seal.json') if (base/'buyable-seal.json').is_file() else None),encoding='utf8')
    if (base/'chart-context.json').is_file():
        (base/'chart-review.md').write_text(chart_table(get('chart-context.json'),get('latest-research.json')),encoding='utf8')
if __name__=='__main__':main()
