"""Fund each clock on the same two alternating accounts and compute closing-NAV return and drawdown."""
import argparse,collections,hashlib,json
from pathlib import Path
try:
    from . import offline_tech_equity as eq
    from .build_offline_clock_panel import CLOCKS
except ImportError:
    import offline_tech_equity as eq
    from build_offline_clock_panel import CLOCKS

def run(panel,cal,asof,root,halts):
    data=eq.read_lines(panel);base=collections.defaultdict(list);idx={d:i for i,d in enumerate(cal)}
    for s in data:base[s['D']].append(s)
    def schedules(clock):
        ss=[]
        for d,gr in base.items():
            seats=[]
            for s in gr:
                ds=s['exit_dates'];ex=max((v for v in ds.values() if v),default=None) if clock is None else ds[clock]
                seats.append(dict(code=s['code'],filled=s['filled'],entry_price=s['entry_price'],exit_date=ex if s['filled'] else None,slot_return=None if clock is None else s['returns'][clock]))
            ss.append(dict(D=d,T=gr[0]['T'],U=gr[0]['U'],seats=seats))
        return ss
    quotes=eq.quote_store(schedules(None),cal,asof,root); byclock={}
    for c in CLOCKS:
        s=schedules(c);v=eq.replay(s,cal,asof,quotes,halts);test=eq.replay([d for d in s if d['D']>='20250101'],cal,asof,quotes,halts)
        byclock[c]=dict(overall=v['overall'],counts=v['counts'],years=v['years'],holdout_fresh_cash=test['overall'],first_gap=v['first_unknown_nav_date'],blocked=v['blocked_execution'])
    available={k:v['overall']['return'] for k,v in byclock.items() if v['overall']['complete_marks']}
    best=max(available,key=available.get) if available else None
    return dict(clock_with_highest_terminal_nav=best,all_clocks_complete_nav=len(available),evaluated_clocks=len(CLOCKS),by_clock=byclock,
                panel_sha256=hashlib.sha256(panel.read_bytes()).hexdigest(),description='Two equal opening cash sleeves in alternation, each sleeve split in two equal seats. Retain unfilled seat cash. Mark to daily close, no margin/intraday cash reuse. Fixed fee deducted once. Holdout portfolio starts flat on first 2025 signal day.')
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for n in ('panel','suspensions','out'):p.add_argument('--'+n,type=Path,required=True)
    p.add_argument('--market',type=Path,default=Path('/tmp/a5limit'));p.add_argument('--asof',default='20261204');a=p.parse_args()
    halts={(d,c) for key,rs in json.loads(a.suspensions.read_bytes()).items() for d,c in [key.split(':')] if any(v.get('suspend_type')=='S' and not v.get('suspend_timing') and v.get('ts_code')==c and v.get('trade_date')==d for v in rs)}
    ans=run(a.panel,json.loads((a.market/'cal.json').read_bytes()),a.asof,a.market/'daily',halts)
    a.out.write_text(json.dumps(ans,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf8');print(ans['clock_with_highest_terminal_nav'],ans['all_clocks_complete_nav'])
