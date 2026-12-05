"""Build an offline, dependency-free viewer of every ranked stock and its historical simulated return.

Usage: python3 scripts/render_allrank_history.py --rows rows.jsonl.gz --dates dates.json --out results.html
Optional --site-dir creates a small static index and one JS data file for each scored year.
No network, external assets, vendor raw prices, or base64 decompression library is required.
"""
from __future__ import annotations
import argparse
import base64
import collections
import gzip
import json
import math
import statistics
import struct
import zipfile
from pathlib import Path

LAYOUT = struct.Struct('<HHBii')
NULL = -2147483648
SCALE = 10 ** 8
SELL = ('10', '13')
CLOSED = {'已平仓', '顺延平仓'}
SKIP = {'开盘涨停未买', '停牌未买'}


def compact(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(',', ':'), allow_nan=False).replace('<', '\\u003c').replace('\u2028', '\\u2028').replace('\u2029', '\\u2029')


def encode(rows_path, dates_path):
    dates = json.loads(dates_path.read_bytes())
    if [r['D'] for r in dates] != sorted({r['D'] for r in dates}):
        raise ValueError('duplicate/unordered signal date')
    groups = collections.defaultdict(list)
    with (gzip.open if rows_path.suffix == '.gz' else open)(rows_path, 'rt', encoding='utf-8') as f:
        for line in f:
            row = json.loads(line)
            groups[row['D']].append(row)
    stock, statuses = {}, {}
    data, mdates, overrides, summaries = {}, [], {}, collections.defaultdict(lambda: [[], []])
    if set(groups) - {r['D'] for r in dates}:
        raise ValueError('unknown signal date')
    for date in dates:
        d = date['D']
        rows = sorted(groups.get(d, []), key=lambda r:r['rank'])
        n = len(rows); is_ranked = date['state'] == '已出榜'
        if (n != date['n'] if is_ranked else n != 0) or len({r['code'] for r in rows}) != n:
            raise ValueError(('invalid roster', d, n))
        buf = data.setdefault(d[:4], bytearray())
        start = len(buf)//LAYOUT.size
        t = rows[0]['T'] if rows else None; u = rows[0]['U'] if rows else None
        known_days = [0,0]
        day_sum=[[],[]]
        for i, row in enumerate(rows, 1):
            if row['rank'] != i or row['pool'] != n or (t,u) != (row['T'],row['U']):
                raise ValueError(('invalid ranking/entry day', d, i))
            sid = stock.setdefault((row['code'], row['name']), len(stock))
            flags=0; vals=[]
            for j,k in enumerate(SELL):
                s,v,e = row['s'+k],row['n'+k],row['e'+k]
                sidx = statuses.setdefault(s,len(statuses));flags|=sidx<<(4*j)
                if sidx>=16 or v is not None and (not math.isfinite(v) or round(v*SCALE) <= NULL or round(v*SCALE) >= 2**31):
                    raise ValueError(('invalid return/status',d,i))
                if s in CLOSED and (v is None or not row['filled'] or not e) or s in SKIP and (row['filled'] is not False or v != 0) or s not in CLOSED|SKIP and v is not None:
                    raise ValueError(('invalid settlement',d,i,k,s,v))
                vals.append(NULL if v is None else round(v*SCALE))
                summaries[i][j].append((s,v))
                if v is not None:
                    day_sum[j].append(v);known_days[j]+=1
                if e and e != u and s in CLOSED:
                    overrides[f'{d}:{i}:{j}'] = e
            buf.extend(LAYOUT.pack(sid, row.get('promotion_rank') or 0, flags, *vals))
        mdates.append([d,date['state'],date['n'],start,n,t,u,known_days[0],known_days[1],*[statistics.fmean(x) if x else None for x in day_sum]])
    stats=[]
    for i, info in sorted(summaries.items()):
        pairs=[]
        for samples in info:
            allv=[v for s,v in samples if v is not None]
            real=[v for s,v in samples if s in CLOSED]
            pairs.append([len(samples),len(allv),len(real),sum(v>0 for v in real),
                          statistics.fmean(real) if real else None,statistics.median(real) if real else None,min(real) if real else None,
                          statistics.fmean(allv) if allv else None,len(allv)-len(real),len(samples)-len(allv)])
        stats.append(pairs)
    meta=dict(dates=mdates,stocks=list(stock),statuses=list(statuses),extra=overrides,summary=stats,scale=SCALE,size=LAYOUT.size)
    return meta,{y:base64.b64encode(b).decode('ascii') for y,b in data.items() if b}


TOP='''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>DC30 · 五年逐日盈利排名与收益</title><style>
*{box-sizing:border-box}body{margin:0;background:#f7f8f6;color:#1d3036;font:15px/1.5 system-ui,-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;font-variant-numeric:tabular-nums}
main{max-width:1230px;margin:0 auto;padding:35px 26px 50px}header{padding:0 0 17px;border-bottom:2px solid #173e42}h1{margin:5px 0 4px;font-size:clamp(25px,4vw,43px);font-weight:680;letter-spacing:-.035em}h2{font-size:21px;margin:0}p{margin:5px 0}.brand{color:#21605d;font-weight:700;font-size:12px;letter-spacing:.12em}.muted,small{color:#50636b}.strip{display:flex;gap:30px;flex-wrap:wrap;margin-top:20px}.strip b{font-size:23px;line-height:1.15;display:block}.strip small{font-size:12px}button,input,select{font:inherit;min-height:36px;border:1px solid #a8b5b3;border-radius:5px;background:white;color:#20383c;padding:5px 10px}button{cursor:pointer}button:hover,button:focus-visible{border-color:#126165;background:#eff6f4}button:disabled{opacity:.46;cursor:default}button[aria-pressed=true]{background:#174f51;color:white;border-color:#174f51}a{color:#11595d}.tabs,.controls,.line,.top,.pager{display:flex;align-items:center;flex-wrap:wrap;gap:8px}.tabs{margin:20px 0 13px}.tabs button{font-weight:620}.card{background:white;border:1px solid #cbd5d1;border-radius:8px;padding:18px;margin-top:11px}.controls{margin:12px 0}.controls label{font-size:13px;color:#3e585d}.top,.pager{justify-content:space-between;gap:12px}.line{gap:14px}.notice{background:#edf4ef;border-left:3px solid #31756f;padding:8px 11px;margin:12px 0;color:#284343}.meta{padding:10px 0 3px}.scroller{overflow:auto;max-height:65vh;border:1px solid #d0d9d5;border-radius:5px;margin:7px 0}.tbl{border-collapse:separate;border-spacing:0;width:100%;font-size:14px}.tbl th,.tbl td{padding:7px 10px;white-space:nowrap;text-align:right;border-bottom:1px solid #e5e9e7}.tbl th{position:sticky;top:0;background:#eaf0ec;z-index:1;color:#365254;font-weight:650}.tbl .left{text-align:left}.tbl tbody tr:nth-child(even){background:#f7f9f7}.tbl tbody tr:hover{background:#edf5f3}.tbl td small{font-size:11px;color:#52676d}.pos{color:#185c66}.neg{color:#993d23}.flat{color:#4e6067}.num{font-weight:650}.rank{font-weight:700}.empty{padding:20px;text-align:center}.pager{font-size:13px;color:#4f6268}.navrow{margin-bottom:9px}.tiny{font-size:13px}.hit{border:0;background:transparent;color:#155d60;min-height:unset;text-decoration:underline;padding:0}.hide,[hidden]{display:none!important}#status{color:#8a3e28}footer{margin-top:15px;font-size:13px;color:#52666a;max-width:98ch}.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0,0,0,0)}@media(max-width:650px){main{padding:20px 10px}.card{padding:11px}.strip{gap:16px}.tbl td,.tbl th{padding:6px}.tabs{gap:5px}.tabs button{padding:5px 7px}.scroller{max-height:62vh}}
</style></head><body><main><header><div class="brand">DC30 ／ 五年回测</div><h1>逐日盈利排名与收益</h1>
<p class="muted">在 D 日收盘后排出当天全部合格首板。列表按当时的模型名次排列，每笔交易同时列出两个退出时点的模拟结果。</p>
<div class="strip" id="stats"></div><p id="coverageNote" class="muted tiny" style="margin-top:13px"></p></header>
<nav class="tabs" aria-label="查阅方式"><button id="tabDaily" aria-pressed="true">逐日名单</button><button id="tabRank" aria-pressed="false">分名次汇总</button><button id="tabStock" aria-pressed="false">跨日期查股票</button></nav>
<section class="card" id="daily"><div class="top"><h2>当日全部名次</h2><span id="daypos" class="muted tiny"></span></div>
<div class="controls"><button id="prev">上一交易日</button><label for="day">信号日 D</label><select id="day"></select><button id="next">下一交易日</button><label for="jump">跳至</label><input id="jump" type="date"><button id="go">前往</button></div>
<div class="line tiny navrow"><button id="latestClosed">最近全部结算日</button><button id="latestRanked">最近出榜日</button><label>结算待齐的日期 <select id="pending"></select></label></div>
<p id="status" role="status" aria-live="polite"></p><div id="daymeta" class="meta"></div><div class="scroller" id="daytable"></div></section>
<section class="card hide" id="rank"><div class="top"><h2>每个盈利名次的五年表现</h2><label>退出时点 <select id="exit"><option>10:00</option><option>13:01</option></select></label></div>
<p class="muted tiny">每个名次只在当天候选数达到该名次时有一条记录。胜率以已平仓笔数为分母；每席均值计入已确认未买的零收益。</p><div class="scroller" id="ranktable"></div></section>
<section class="card hide" id="stock"><div class="top"><h2>跨日期查股票</h2><span id="hits" class="muted tiny"></span></div><div class="controls"><label for="q">代码或历史简称</label><input id="q" type="search" placeholder="例如 600150 或 中国船舶"><button id="clear">清除</button></div><div id="stocktable" class="scroller"></div><div class="pager"><span id="pages"></span><span><button id="pageprev">上一页</button> <button id="pagenext">下一页</button></span></div></section>
<footer><p>T 为 D 后第一个交易日，按开盘价模拟买入；U 为 T 后第一个交易日。10:00 和 13:01 分别从该时点起寻找可卖分钟，遇停牌或跌停可顺延。每次完整买卖扣除买入名义金额的 0.45%。</p>
<p>已确认未买按 0 计入可结算席位；待买入、持仓待退出或未核实显示“—”。各时点分别使用自己的已知样本。收益是行情模拟，不含大额冲击、排队和账户复利。</p>
</footer><noscript>请在支持 JavaScript 的浏览器中打开本页，以查询全部历史记录。</noscript></main>'''

JS=r"""
'use strict';
(()=>{const M=window.DC30META, Y=window.DC30DATA, days=M.dates;
const $=id=>document.getElementById(id), esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])),
 fd=d=>d?d.slice(0,4)+'-'+d.slice(4,6)+'-'+d.slice(6):'—',int=v=>v.toLocaleString('en-US'),pc=(v,k=2)=>v==null?'—':(v>0?'+':v<0?'−':'')+Math.abs(v*100).toFixed(k)+'%',cl=v=>v==null||!v?'flat':v>0?'pos':'neg',
 tag=(v,k=2)=>'<span class="num '+cl(v)+'">'+pc(v,k)+'</span>',
 opt=(v,s)=>'<option value="'+esc(v)+'">'+esc(s)+'</option>',
 table=(heads,lines)=>'<table class="tbl"><thead><tr>'+heads.map(v=>'<th scope="col" class="'+(v[1]?'left':'')+'">'+esc(v[0])+'</th>').join('')+'</tr></thead><tbody>'+lines.join('')+'</tbody></table>',
 td=(v,left=false)=>'<td'+(left?' class="left"':'')+'>'+v+'</td>',tr=a=>'<tr>'+a.join('')+'</tr>';
const view={};for(const [y,b64] of Object.entries(Y)){let b=Uint8Array.from(atob(b64),c=>c.charCodeAt(0));if(b.byteLength%M.size)throw Error('日期分片不完整');view[y]=new DataView(b.buffer)}
const dmap=new Map(days.map((d,i)=>[d[0],i])),dates=days.map(d=>d[0]),scored=days.filter(d=>d[1]==='已出榜'),ranked=scored.filter(d=>d[4]>0),isClosed=d=>d[4]>0&&d[4]===d[7]&&d[4]===d[8],lastDone=ranked.filter(isClosed).at(-1),lastRank=ranked.at(-1),incomplete=ranked.filter(d=>!isClosed(d)),look=(v)=>String(v??'').toLowerCase().replace(/\s/g,'');
const read=(d,i)=>{const vv=view[d[0].slice(0,4)],o=(d[3]+i)*M.size,id=vv.getUint16(o,true),flag=vv.getUint8(o+4),rate=j=>{let z=vv.getInt32(o+5+j*4,true);return z===-2147483648?null:z/M.scale};
return {id,rk:i+1,pr:vv.getUint16(o+2,true),status:[M.statuses[flag&15],M.statuses[flag>>4]],rate:[rate(0),rate(1)]}};
const actually=(d,r,j)=>['已平仓','顺延平仓'].includes(r.status[j])?(M.extra[d[0]+':'+r.rk+':'+j]||d[6]):null;
const result=(d,r,j)=>td(tag(r.rate[j],3))+td(esc(r.status[j])+(actually(d,r,j)&&actually(d,r,j)!==d[6]?'<br><small>'+fd(actually(d,r,j))+'</small>':''));
const h=[['盈利名次',true],['股票代码',true],['历史简称',true],['晋级名次'],['10:00 净收益'],['10:00 状态'],['13:01 净收益'],['13:01 状态']];
function row(d,i,search){let r=read(d,i),[code,name]=M.stocks[r.id];return tr([...(search?[td('<button class="hit" data-d="'+d[0]+'">'+fd(d[0])+'</button>',true)]:[]),td('<span class="rank">盈'+r.rk+'</span>',true),td(esc(code),true),td(esc(name),true),td(r.pr||'—'),result(d,r,0),result(d,r,1)])}
let ix=dmap.get((lastDone||lastRank||days[0])[0]);
function showDay(i){if(i<0||i>=days.length)return;ix=i;const d=days[i];$('day').value=d[0];$('jump').value=fd(d[0]);$('prev').disabled=i===0;$('next').disabled=i===days.length-1;$('pending').value='';$('status').textContent='';$('daypos').textContent=fd(dates[0])+' 至 '+fd(dates.at(-1));
if(d[1]!=='已出榜'){$('daymeta').innerHTML='<b>'+fd(d[0])+'</b> · 当日有 '+int(d[2])+' 只候选。';$('daytable').innerHTML='<p class="empty">此日用于模型初始训练，没有冻结的盈利排名。</p>';return}
$('daymeta').innerHTML='<p><b>'+fd(d[0])+'</b> · 全部 '+int(d[4])+' 只　<span class="muted">T '+fd(d[5])+'　U '+fd(d[6])+'</span></p><p class="tiny muted">全池可结算席位均值　10:00 '+tag(d[9],3)+'（'+d[7]+'/'+d[4]+'）　13:01 '+tag(d[10],3)+'（'+d[8]+'/'+d[4]+'）</p>';
$('daytable').innerHTML=d[4]?table(h,Array.from({length:d[4]},(_,j)=>row(d,j,false))):'<p class="empty">当天已核实无合格首板。</p>';$('daytable').scrollTop=0}
function showRank(){const j=$('exit').selectedIndex;const rh=[['盈利名次',true],['候选记录'],['已平仓'],['胜率'],['单笔平均净收益'],['单笔中位数'],['单笔最差'],['已确认未买'],['待结算或未核实'],['可结算席位数'],['每席平均净收益']];
$('ranktable').innerHTML=table(rh,M.summary.map((s,i)=>{const a=s[j];return tr([td('<b>盈'+(i+1)+'</b>',true),td(int(a[0])),td(int(a[2])),td(a[2]?(100*a[3]/a[2]).toFixed(2)+'%':'—'),td(tag(a[4],3)),td(tag(a[5],3)),td(tag(a[6],3)),td(int(a[8])),td(int(a[9])),td(int(a[1])),td(tag(a[7],3))])}));$('ranktable').scrollTop=0}
let matches=[],page=0;
function stockPage(){let nx=Math.ceil(matches.length/100),slice=matches.slice(page*100,(page+1)*100);$('hits').textContent=$('q').value?'共 '+int(matches.length)+' 条历史记录':'';
$('stocktable').innerHTML=slice.length?table([['信号日 D',true],...h],slice.map(([i,j])=>row(days[i],j,true))):'<p class="empty">'+($('q').value?'没有匹配记录。':'输入代码或历史简称，查看这只股票在不同信号日的名次与回测收益。')+'</p>';
$('pages').textContent=nx?'第 '+(page+1)+' / '+nx+' 页，每页最多 100 条。':'';$('pageprev').disabled=!page;$('pagenext').disabled=page+1>=nx;$('stocktable').scrollTop=0}
function search(){const q=look($('q').value);matches=[];page=0;if(q){let ids=new Set();M.stocks.forEach(([c,n],i)=>{if(look(c).includes(q)||look(n).includes(q))ids.add(i)});if(ids.size)for(let i=days.length-1;i>=0;i--){const d=days[i],v=view[d[0].slice(0,4)];for(let j=0;j<d[4];j++)if(ids.has(v.getUint16((d[3]+j)*M.size,true)))matches.push([i,j])}}
stockPage()}
function mode(s){for(const [t,k] of [['Daily','daily'],['Rank','rank'],['Stock','stock']]){$('tab'+t).setAttribute('aria-pressed',String(s===k));$(k).classList.toggle('hide',s!==k)}if(s==='rank')showRank();if(s==='stock'){$('q').focus();stockPage()}}
$('tabDaily').onclick=()=>mode('daily');$('tabRank').onclick=()=>mode('rank');$('tabStock').onclick=()=>mode('stock');
$('day').innerHTML=days.map(d=>opt(d[0],fd(d[0])+' · '+(d[1]==='已出榜'?d[2]+'只':'训练期'))).join('');
$('pending').innerHTML=opt('',incomplete.length+' 个交易日')+incomplete.map(d=>opt(d[0],fd(d[0]))).join('');$('pending').disabled=!incomplete.length;$('pending').onchange=e=>{if(e.target.value)showDay(dmap.get(e.target.value))};
$('day').onchange=e=>showDay(dmap.get(e.target.value));$('prev').onclick=()=>showDay(ix-1);$('next').onclick=()=>showDay(ix+1);$('jump').min=fd(dates[0]);$('jump').max=fd(dates.at(-1));
function jump(){const t=$('jump').value.replace(/-/g,'');if(dmap.has(t))showDay(dmap.get(t));else $('status').textContent='该日期没有交易日记录，请从信号日列表选择。'}$('go').onclick=jump;$('jump').onkeydown=e=>{if(e.key==='Enter')jump()};
$('latestClosed').disabled=!lastDone;$('latestClosed').onclick=()=>{if(lastDone)showDay(dmap.get(lastDone[0]))};$('latestRanked').disabled=!lastRank;$('latestRanked').onclick=()=>{if(lastRank)showDay(dmap.get(lastRank[0]))};
$('exit').onchange=showRank;$('q').oninput=search;$('clear').onclick=()=>{$('q').value='';search();$('q').focus()};$('pageprev').onclick=()=>{page--;stockPage()};$('pagenext').onclick=()=>{page++;stockPage()};
$('stocktable').onclick=e=>{let b=e.target.closest('button[data-d]');if(b){mode('daily');showDay(dmap.get(b.dataset.d))}};
$('stats').innerHTML=[[int(days.length),'研究交易日'],[int(scored.length),'已出榜交易日'],[int(ranked.reduce((v,d)=>v+d[4],0)),'盈利排名记录'],['盈'+int(M.summary.length),'样本内最大名次']].map(([v,s])=>'<div><b>'+v+'</b><small>'+s+'</small></div>').join('');
$('coverageNote').textContent='最近所有席位均已结算的信号日 '+(lastDone?fd(lastDone[0]):'暂无')+'　·　最近出榜日 '+(lastRank?fd(lastRank[0]):'暂无')+'　·　仍有待结或未核实席位的日期 '+(incomplete.length<=4?incomplete.map(d=>fd(d[0])).join('、')||'无':int(incomplete.length)+' 天');
showDay(ix);stockPage();
})();
"""


def render(rows, dates, dest, *, site_dir=None, zipped=False):
    meta, payload = encode(rows, dates)
    dest.parent.mkdir(parents=True, exist_ok=True)
    meta_js='window.DC30META='+compact(meta)+';window.DC30DATA={};'
    shards={k:'window.DC30DATA['+compact(k)+']='+compact(v)+';' for k,v in payload.items()}
    dest.write_text(TOP+'\n<script>'+meta_js+'\n'+'\n'.join(shards.values())+'</script>\n<script>'+JS+'</script></body></html>',encoding='utf-8')
    if zipped:
        with zipfile.ZipFile(dest.with_suffix('.zip'),'w',compression=zipfile.ZIP_DEFLATED,compresslevel=9) as z:
            z.write(dest, dest.name)
    if site_dir:
        site_dir.mkdir(parents=True, exist_ok=True)
        shell=TOP+'\n<script>'+meta_js+'</script>\n'
        for key, val in shards.items():
            fn='data-'+key+'.js';(site_dir/fn).write_text(val,encoding='utf-8');shell+='<script src="'+fn+'"></script>\n'
        (site_dir/'index.html').write_text(shell+'<script>'+JS+'</script></body></html>',encoding='utf-8')
    print(dest, dest.stat().st_size, 'bytes;',sum(d[4] for d in meta['dates']),'encoded rows;',len(meta['dates']),'dates')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--rows',type=Path,required=True);p.add_argument('--dates',type=Path,required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--site-dir',type=Path);p.add_argument('--zip',action='store_true');a=p.parse_args();render(a.rows,a.dates,a.out,site_dir=a.site_dir,zipped=a.zip)
