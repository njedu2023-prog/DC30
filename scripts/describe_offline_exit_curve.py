"""Export a compact, reproducible intraday return curve from a verified two-seat panel."""
import argparse,collections,gzip,hashlib,html,json,math,statistics
from pathlib import Path
try:
    from .build_offline_clock_panel import CLOCKS, read_lines
except ImportError:
    from build_offline_clock_panel import CLOCKS,read_lines

def calc(rows):
    groups=collections.defaultdict(list)
    for row in rows:groups[row['D']].append(row)
    out={}
    for period,pred in [('all',lambda d:True),('2022-24',lambda d:d<'20250101'),('2025-26',lambda d:d>='20250101')]+[(y,lambda d,y=y:d.startswith(y)) for y in sorted({d[:4] for d in groups})]:
        gs=[[dict(r) for r in sorted(g,key=lambda x:x['rank'])] for d,g in groups.items() if pred(d) and len(g)==2 and all(r['returns'][k] is not None for r in g for k in CLOCKS)]
        if not gs:continue
        fees={};byclock={}
        for k in CLOCKS:
            days=[(g[0]['returns'][k]+g[1]['returns'][k])/2 for g in gs]
            filled=[r['returns'][k] for g in gs for r in g if r['filled']]
            byclock[k]=dict(mean=statistics.fmean(days),median_day=statistics.median(days),win_days=sum(v>0 for v in days),closed=len(filled),
                mean_closed=statistics.fmean(filled),win_closed=statistics.fmean(v>0 for v in filled),rank1=statistics.fmean(g[0]['returns'][k] for g in gs),
                rank2=statistics.fmean(g[1]['returns'][k] for g in gs))
        out[period]=dict(days=len(gs),clocks=byclock)
    return out


def graph(path,curves):
    from xml.etree import ElementTree as E
    data=[(text,color,[curves[period]['clocks'][c]['mean']*100 for c in CLOCKS]) for text,color,period in
          [('五年','#125877','all'),('2022–2024','#a15825','2022-24'),('2025–2026','#247752','2025-26')]]
    lo=math.floor(min(min(v) for _,_,v in data)*4)/4; hi=math.ceil(max(0,max(max(v) for _,_,v in data))*4)/4
    w,h=960,420;L,R,T,B=84,926,86,323
    X=lambda i:L+(R-L)*i/(len(CLOCKS)-1)
    Y=lambda v:B-(B-T)*(v-lo)/(hi-lo)
    q=['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 420" role="img" aria-labelledby="title"><title id="title">盈1和盈2在不同固定退出时点的平均扣费收益</title><rect width="960" height="420" fill="white"/><g font-family="sans-serif" fill="#223944"><text x="30" y="35" font-size="23" font-weight="bold">盈1、盈2在不同固定时点退出的平均净收益</text><text x="30" y="62" font-size="14">同日两席等权，未成交保留现金；每笔买卖往返成本 0.45%</text>']
    v=lo
    while v <= hi+.00001:
        yy=Y(v);q.append(f'<path d="M{L} {yy} H{R}" stroke="{("#74878a" if abs(v)<1e-8 else "#dce4e6")}"/><text x="73" text-anchor="end" y="{yy+5}" font-size="13">{v:.2f}%</text>');v+=.25
    ticks=['09:30','10:00','10:30','11:00','13:00','13:30','14:00','14:30','15:00']
    for c in ticks:
        x=X(CLOCKS.index(c));q.append(f'<text x="{x:.1f}" y="345" text-anchor="middle" font-size="12">{c}</text>')
    for idx,(name,col,vs) in enumerate(data):
        pts=' '.join(('M' if i in (0,1,CLOCKS.index('13:00'),len(CLOCKS)-1) else 'L')+f'{X(i):.2f},{Y(v):.2f}' for i,v in enumerate(vs))
        q+=[f'<path d="{pts}" fill="none" stroke="{col}" stroke-width="{2.8 if not idx else 1.7}"/>']
        for i in (0,len(CLOCKS)-1):q+=[f'<circle cx="{X(i):.2f}" cy="{Y(vs[i]):.2f}" r="3" fill="{col}"/>']
        x=260+idx*155;q.append(f'<path d="M{x} 374 h26" stroke="{col}" stroke-width="3"/><text x="{x+30}" y="379" font-size="15">{name}</text>')
    q.append('<text x="30" y="403" font-size="12">首尾单点为预挂开盘与收盘竞价代理。横轴按可交易分钟排列，跳过午休。</text></g></svg>')
    path.write_text('\n'.join(q),encoding='utf8');E.parse(path)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--panel',type=Path,required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--chart',type=Path);a=p.parse_args()
    z=calc(read_lines(a.panel));a.out.parent.mkdir(exist_ok=True,parents=True);a.out.write_text(json.dumps(z,ensure_ascii=False,separators=(',',':'),allow_nan=False)+'\n')
    if a.chart:graph(a.chart,z)
