"""Write the public research report from validated clock panels, never publishing raw vendor quotes."""
import argparse,json,shutil
from pathlib import Path
def load(p):return json.loads(p.read_bytes())
def pct(x,n=3):return '—' if x is None else f'{x:+.{n}%}'.replace('-','−')
def pp(x,n=3):return '—' if x is None else f'{x*100:+.{n}f}'.replace('-','−')
def srows(r):
    return {k:r[k] for k in ('signal_window','scored_days','matured_common_days','excluded_days','annual_common_days','full_sample_winners','annual_hindsight_winners','best_full_interior','fixed_holdout','expanding_yearly','expanding_oos','top2_grid_simultaneous_ci')}
def run(root,out):
    out.mkdir(parents=True,exist_ok=True);m=load(root/'minutes/manifest.json')
    result={'method':'Retrospective research only. Frozen full rankings, only U sell clock varies. Rates are fractions; positive drawdowns are loss magnitudes.',
            'source':{k:m[k] for k in ['asof','requested','returned','by_source','zero_or_gaps','flagged']},'models':{}}
    regs={}
    for key in ['primary','complete']:
        u=root/key;ev=load(u/'evaluation.json');eq=load(u/'accounts.json');ex=load(u/'execution-audit.json');curve=load(u/'curves.json')
        import hashlib
        assert ex['suspension_sha256']==hashlib.sha256((root/'all-confirmed-suspensions.json').read_bytes()).hexdigest()
        assert ev['input_sha256']==eq['panel_sha256']==hashlib.sha256((u/'exit-panel.jsonl.gz').read_bytes()).hexdigest()
        if ex['baseline_mismatches']:raise ValueError(('10:00 mismatch',key,ex['baseline_mismatches'][:3]))
        if abs(ev['all_clocks']['10:00']['top2']['mean_net']-curve['all']['clocks']['10:00']['mean'])>1e-12:raise ValueError('independent coverage mismatch')
        if len(ev['clocks'])!=239:raise ValueError('incomplete grid')
        value=dict(**srows(ev),grid_size=len(ev['clocks']),execution_counts=ex['counts'],unknown_mature_seats=len(ex['unknown_mature_seats']),
            baseline_mismatches=len(ex['baseline_mismatches']),baseline=ev['all_clocks']['10:00'],
            baseline_account=eq['by_clock']['10:00'],net_winner_account=eq['by_clock'][ev['full_sample_winners']['top2']['clock']],
            preselected_account=eq['by_clock'][ev['fixed_holdout']['winners_selected_in_train']['top2']['clock']],
            account_hindsight_time=eq['clock_with_highest_terminal_nav'],account_hindsight=eq['by_clock'].get(eq['clock_with_highest_terminal_nav']),
            all_clocks_complete_nav=eq['all_clocks_complete_nav'],net_winner_exit_counts=ex['by_clock'][ev['full_sample_winners']['top2']['clock']])
        result['models'][key]=value;regs[key]=(ev,eq)
    z=result['models']['primary'];ev,eq=regs['primary'];w=z['full_sample_winners']['top2']['clock'];hold=z['fixed_holdout'];hc=hold['winners_selected_in_train']['top2']['clock'];ht=hold['test_policies']['top2'];N=z['matured_common_days'];cur=ev['all_clocks']
    txt=['# DC30 盈1、盈2的 T+1 退出时点五年回测','',
         f'常规重训版固定盈1、盈2，按同日两个等额席位的平均扣费收益比较，五年事后最高时点为 **{w}**，每席 **{pct(cur[w]["top2"]["mean_net"])}**，原 10:00 为 **{pct(cur["10:00"]["top2"]["mean_net"])}**。共比较 {len(ev["clocks"])} 种退出时点，使用相同的 {N:,} 个已到期信号日。',
         '',f'仅以 2022–2024 年已揭晓的交易选时，选出 **{hc}**。将该时点提前固定，2025 年至 2026 年 12 月 4 日的 {ht["selected"]["days"]} 个共同信号日，每席 **{pct(ht["selected"]["mean_net"])}**，10:00 为 **{pct(ht["baseline_10"]["mean_net"])}**，平均差 **{pp(ht["paired_delta"]["mean_net"])} 个百分点**。20 个交易日分块重抽 5,000 次，差值的 95% 区间为 **{pp(ht["delta_ci95"]["low"])} 至 {pp(ht["delta_ci95"]["high"])} 个百分点**。这是对选卖点的时间留出检验；同一历史时期曾用于研究整体模型。',
         '','![不同退出时点的扣费收益](clock-curve.svg)','','## 常规版的同日比较','',
         '| 固定退出时点 | 盈1每席均净收益 | 盈2每席均净收益 | 两席平均 | 相对10点（百分点） | 已平仓单笔胜率 |','|---|---:|---:|---:|---:|---:|']
    for c in sorted({'09:25','09:30','09:35','09:45','10:00','10:30','11:00','13:00','14:00','14:30','14:56','15:00',w,hc}):
        v=cur[c];txt.append(f'| {c} | {pct(v["rank1"]["mean_net"])} | {pct(v["rank2"]["mean_net"])} | {pct(v["top2"]["mean_net"])} | {pp(v["top2"]["delta_10"])} | {v["top2"]["positive_closed_trades"]:.2%} |')
    txt+=['','## 分名次与模型验证','','| 排序版本、席位 | 五年事后最佳 | 五年该时点每席收益 | 2022–24选定 | 后两年选定时点收益 | 后两年10:00收益 |','|---|---:|---:|---:|---:|---:|']
    for key,model in result['models'].items():
        nom='常规重训版' if key=='primary' else '仅完整样本训练版'
        for gr,label in [('top2','前二等权'),('rank1','盈1'),('rank2','盈2')]:
            q=model['full_sample_winners'][gr];f=model['fixed_holdout'];t=f['test_policies'][gr]
            txt.append(f'| {nom} · {label} | {q["clock"]} | {pct(q["mean_net"])} | {f["winners_selected_in_train"][gr]["clock"]} | {pct(t["selected"]["mean_net"])} | {pct(t["baseline_10"]["mean_net"])} |')
    band=z['top2_grid_simultaneous_ci']['best_delta_band']
    txt+=['',f'比较239种时点容易选中偶然较好的一分钟。对前二所有固定时点同时计算分块重抽区间，全期最高时点相对10:00的平均收益差范围为 {pp(band[0])} 至 {pp(band[1])} 个百分点（约95%同时区间）。']
    sep=hold['test_policies']['separate_rank_times'];txt+=['',f'两只票分别按各自在 2022–2024 年选出的时点卖出，留后期间两席等权收益为 {pct(sep["selected"]["mean_net"])}，相对统一 10:00 为 {pp(sep["paired_delta"]["mean_net"])} 个百分点。',
        '','## 每年的表现','',f'最后两列对每一年应用同一个五年事后最佳时点 {w}。逐年前推列在上一年结束后重新选时，只用当年首个 D 以前已观察到的退出结果。','',
        '| 年份 | 可比天数 | 当年事后最佳 | 逐年前推选定 | 逐年前推每席收益 | 固定10:00 | 固定五年最佳 |','|---|---:|---:|---:|---:|---:|---:|']
    for y,n in z['annual_common_days'].items():
        f=z['expanding_yearly'].get(y); yc=z['annual_hindsight_winners'][y]['top2']['clock'];txt.append(f'| {y} | {n} | {yc} | {f["choices"]["top2"]["clock"] if f else "训练期"} | {pct(f["test"]["top2"]["selected"]["mean_net"] if f else None)} | {pct(cur["10:00"]["top2"]["annual"][y])} | {pct(cur[w]["top2"]["annual"][y])} |')
    txt+=['','## 按相同资金复算','',
          '资金分成两个交替启用的子账户，每个子账户的开盘可用现金平均分给两个席位。未买留现金，延后卖出的持仓占用原资金，按收盘盯市。按原规则扣费，未另加冲击成本、排队和整手限制。','',
          '| 常规版策略 | 时点 | 五年累计收益 | 最大收盘回撤 |','|---|---:|---:|---:|']
    accounted=set()
    for label,c in [('原规则','10:00'),('平均每席收益最高',w),('2022–24预选',hc),('按账户期末净值事后最高',eq['clock_with_highest_terminal_nav'])]:
        if c in accounted:continue
        accounted.add(c);a=eq['by_clock'][c]['overall'];txt.append(f'| {label} | {c} | {pct(a["return"],2)} | {a["max_drawdown"]:.2%} |' if a['max_drawdown'] is not None else f'| {label} | {c} | {pct(a["return"],2)} | 未核全 |')
    txt+=['','## 样本与成交假设','',
          '五年研究池覆盖 2021-12-06 至 2026-12-04。前 20 个交易日作为排序模型的初始训练期，实际有排名的 D 从 2022-01-04 开始。只改变退出时点，沿用当时已冻结的两只股票、买入价及 0.45% 往返成本。T 是 D 之后首个交易日，T+1 是买入后的下一交易日。',
          f'补核两版持仓及顺延日合计 {m["returned"]:,} 个有交易记录的股票日。主模型有 {ex_count(z,"seats"):,} 个计划席位，{ex_count(z,"mature_buys"):,} 笔买入已到 T+1，{ex_count(z,"nonfill")} 席未成交，{ex_count(z,"unmatured")} 席截至期末未到期。未成交算零，未到期不算。所有时点共用同一可比较样本。主版 10:00 的收益及卖出日逐席核对旧档，差异数为 {z["baseline_mismatches"]}。',
          '09:30–11:29 及 13:00–14:56 各取每分钟开始后第一笔成交价的分钟线代理；例如标记 10:01 的分钟线对应 10:00 开始。09:25 是事前挂单参与开盘、按官方首笔开盘价模拟的独立政策。15:00 是事先在 14:57–15:00 收盘集合竞价报单且有成交量的撮合价代理。14:57、14:58、14:59 没有拆成三个独立连续竞价卖点。规则来源见[上交所](https://www.sse.com.cn/lawandrules/sselawsrules2025/stocks/exchange/c/c_20260424_10816482.shtml)、[深交所](https://investor.szse.cn/institute/rules/t20230629_601434.html)及[Tushare分钟行情](https://tushare.pro/document/2?doc_id=370)。',
          '分钟无量或开价处于跌停不假定成交，当日后续可卖时才卖。收盘也卖不出则顺延，从后续交易日的第一个连续竞价分钟重新寻找成交。缺行情不能作为停牌或卖出证据。收益按参考昨收衔接除权，不能还原券商逐笔成交、排队次序或资金容量。开收盘订单需要在撮合以前发出，官方开盘价也可能来自连续竞价首笔。',
          '常规版及仅完整样本训练版都始终对全池打分。本检验没有改动线上排序、卖点或数据源。','',
          '[常规版全部239个时点](primary-clocks.md) · [完整样本版全部时点](complete-clocks.md) · [检验结果](summary.json)','']
    (out/'README.md').write_text('\n'.join(txt),encoding='utf8')
    (out/'summary.json').write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf8')
    for key in regs:shutil.copyfile(root/key/'evaluation-clocks.md',out/(key+'-clocks.md'))
    shutil.copyfile(root/'primary/curves.svg',out/'clock-curve.svg')
def ex_count(x,k):return x['execution_counts'].get(k,0)
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',required=True,type=Path);p.add_argument('--out',required=True,type=Path);a=p.parse_args();run(a.root,a.out)
