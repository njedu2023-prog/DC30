"""DC30 research-only D-close predictors. No order, fit, or forecast interfaces."""
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from math import isfinite, prod
from statistics import stdev

VERSION = 'dc30.quant-panel.v1'
WINDOWS = (5, 20, 60)
FAMILIES = {}


def fields(group, prefix, source, units):
    """Stable predictor names. Never flatten unknown fields or copy outcomes into X."""
    for unit, names in units.items():
        for key in names.split():
            FAMILIES[prefix+key] = dict(group=group, source=source, unit=unit)


fields('模型原始输入', 'input.', '冻结前、填补前的模型向量', {
    '比例':'d_gap seal_ratio turnover bias5 bias10 bias20 bias30 bias60 macd_dif_pct macd_dea_pct macd_hist_pct',
    '倍数':'vol_ratio5 vol_ratio20 amount_ratio5 amount_ratio20','次数':'opens','距09:30的自然分钟':'first last',
    'ln(1+成交额元)':'log_amount','指标值':'kdj_j'})
fields('量价与流动性','ctx.','D 日快照 / daily、daily_basic、stock_basic', {
    '元/股':'open high low close pre_close ma5 ma10 ma20 ma30 ma60','手':'vol','千元':'amount','比例':'vol_share amount_share',
    '万元':'total_mv float_mv','百分数':'turnover_rate_f','倍数':'volume_ratio','指标值':'kdj_k kdj_d','根':'history_bars price_bars kdj_bars','类别':'industry'})
fields('竞价与封板','ctx.auction.','D 日 stk_auction，原始口径',{'元/股':'price','股':'vol','元':'amount'})
fields('竞价与封板','ctx.intraday.','D 日 intraday_features 中已观测的 1 分钟摘要',{
    '根':'minute_rows','次数':'limit_touch_count open_board_count reseal_count','分钟':'reseal_minutes_avg late_limit_hold_minutes',
    '元/股':'intraday_vwap','上游原值':'late_volume_ratio late_price_change_pct'})
fields('行情环境','market.','D 日沪深主板有效日线',{'只':'observed up flat down'})
fields('中期动量与风险','ext.','同一股票连续开市日，close / 当日有效参考价；窗口含 D',{
    '比例':' '.join(f'{m}_{w}' for w in WINDOWS for m in ('return','volatility','max_drawdown'))})
fields('行业与市场','ext.','D 日主板有效日线和当日行业，不用日后行业分类',{
    '只':'industry_observed industry_firstboards','比例':'industry_up_share industry_mean_return'})
fields('估值与股本','ext.','D 日 daily_basic；保留原始单位和负估值',{
    '倍数':'pe_ttm pb ps_ttm','万股':'total_share float_share free_share','百分数':'dv_ttm'})
fields('相对强度','pool.','同一 D 的全首板池，非空值并列取中秩，百分位=(中秩−0.5)/有效数',{
    '百分位(0至1)':'turnover_pct amount_pct seal_ratio_pct opens_pct'})
fields('相对强度','pool.','当日完整名单，列入行业的首板只数除以全池只数',{'只':'size','比例':'industry_share'})


def num(v):
    if isinstance(v,bool):return None
    try:
        x=float(v)
    except (ValueError,TypeError):return None
    return x if isfinite(x) else None


def window_features(history, sessions):
    lookup={r['trade_date']:r for r in history}; out={}
    for w in WINDOWS:
        rs=[]
        for day in sessions[-w:]:
            bar=lookup.get(day,{})
            price,ref=(num(bar.get(k)) for k in ('close','pre_close'))
            if price is None or ref is None or min(price,ref)<=0 or not (num(bar.get('vol')) or 0)>0:break
            rs.append(price/ref-1)
        ret=vol=dd=None
        if len(rs)==w:
            ret=prod(1+r for r in rs)-1;vol=stdev(rs)
            nav=peak=1.;dd=0.
            for r in rs:
                nav*=1+r;peak=max(peak,nav);dd=min(dd,nav/peak-1)
        out.update({f'return_{w}':ret,f'volatility_{w}':vol,f'max_drawdown_{w}':dd})
    return out


def industry_context(observations, firstboards):
    groups=defaultdict(list)
    for industry,ret in observations:
        if industry and ret is not None:groups[industry].append(ret)
    pool=Counter(firstboards)
    return {k:dict(industry_observed=len(v),industry_firstboards=pool[k],
                   industry_up_share=sum(x>0 for x in v)/len(v),industry_mean_return=sum(v)/len(v))
            for k,v in groups.items()}


def cohort_vectors(feature):
    rows=feature['rows'];market=feature.get('context',{}).get('market_main_board',{})
    distributors={'turnover_pct':('inputs','turnover'),'amount_pct':('context','amount'),
                  'seal_ratio_pct':('inputs','seal_ratio'),'opens_pct':('inputs','opens')}
    known={k:sorted(v for r in rows if (v:=num(r[p].get(f))) is not None) for k,(p,f) in distributors.items()}
    sectors=Counter(r['context'].get('industry') for r in rows)
    for r in rows:
        c=r['context'];sector=c.get('industry')
        pool={'size':len(rows),'industry_share':sectors[sector]/len(rows) if sector else None}
        for k,(p,f) in distributors.items():
            a=known[k];v=num(r[p].get(f))
            pool[k]=(bisect_left(a,v)+bisect_right(a,v))/(2*len(a)) if v is not None else None
        src={'input':r['inputs'],'ctx':c,'market':market,'ext':c.get('research_v1',{}),'pool':pool}
        values={}
        for key,spec in FAMILIES.items():
            parts=key.split('.');v=src[parts[0]]
            for part in parts[1:]:v=v.get(part) if isinstance(v,dict) else None
            values[key]=v if spec['unit']=='类别' and isinstance(v,str) and v else num(v)
        yield r,values


def coverage(feature):
    groups=Counter();known=Counter()
    for _,vals in cohort_vectors(feature):
        for key,v in vals.items():
            g=FAMILIES[key]['group'];groups[g]+=1;known[g]+=v is not None
    return {g:{'observed':known[g],'possible':n} for g,n in sorted(groups.items())}


def contract():
    return dict(version=VERSION,source='njedu2023-prog/a-share-top3-data',timezone='Asia/Shanghai',
        primary_key=['D','code'],features_as_of='D_close_before_T',fields=FAMILIES,
        audit_only=['frozen_at','recorded_at','origin','model_version','model_sha256','prediction_audit'],
        outcome_only=['promoted','seat_net_return','filled_net_return','status','reason','t_auction',
                      't_close_change','sell_date','sell_time','bar_end','market_evidence'],
        targets={
            'promotion':'T 日收盘封二板，用已核验布尔结果。缺少核验保留空。',
            'profit':'U 日到期、已扣费的模拟席位收益。确认未成交记 0，未知、受限和待退出保持空。',
            'filled_return':'只对有买卖证据的模拟成交计算，不含现金席位。'},
        missing=['not_collected_in_vintage','insufficient_verified_window','not_observed_or_not_applicable'],
        comparisons=['同日全池等权','盈利前十','盈1至盈10','晋级前十对全池','原盈利分对盈4修正分'],
        planned_separate_targets=['封板后延持至开板','其他预登记退出时点','实际券商成交及滑点'])
