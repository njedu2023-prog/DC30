/* Static reader. All quotes, models, and accounting decisions are made upstream. */
"use strict";
(() => {
const $=id=>document.getElementById(id), el=(tag,text)=>{const n=document.createElement(tag); if(text!=null)n.textContent=text;return n;};
const set=(id,t)=>{$(id).textContent=t;}, visible=(id,b)=>{$(id).hidden=!b;};
const datere=/^\d{8}$/, date=s=>datere.test(s)?s.slice(0,4)+"-"+s.slice(4,6)+"-"+s.slice(6):"待核实";
const num=x=>typeof x==="number"&&Number.isFinite(x), fixed=x=>num(x)?x.toLocaleString("zh-CN",{minimumFractionDigits:2,maximumFractionDigits:2}):"待核实";
const pct=(x,sign=false)=>num(x)?(sign&&x>0?"+":"")+(100*x).toFixed(2)+"%":"待核实";
const direction=(cell,x)=>{if(num(x)&&x!==0)cell.className=x>0?"up":"down";};
const cell=(tr,t)=>tr.appendChild(el("td",t)), msg=(id,t)=>{set(id,t||"");visible(id,!!t);};
const opts=(select,values,value)=>{select.replaceChildren(...values.map(([v,text])=>new Option(text,v))); select.value=value;};
const order=(a,b)=>String(a).localeCompare(String(b));
const launchAt=new URL(location.href); const RAW="https://raw.githubusercontent.com/njedu2023-prog/DC30/main/docs/data/";
const live=location.hostname==="njedu2023-prog.github.io"&&/^\/DC30(?:\/|$)/.test(location.pathname);
let day=null,dates=[],latestD=null,sort="promotion",accounts=[],accountError="",stats=null,tab="trades",rank=1,requestId=0,transportWarnings=new Set();
async function remote(path){
  let res;
  try {res=await fetch(path,{cache:"no-store",signal:AbortSignal.timeout(12000)});}
  catch(e){throw new Error("网络连接失败",{cause:e});}
  if (!res.ok)throw new Error("HTTP "+res.status);
  return res;
}
async function read(file) {
  const fallback=new URL("data/"+file,document.baseURI);
  let res,base=fallback.href;
  if(live){
    try{base=RAW+file;res=await remote(base);}
    catch{base=fallback.href;transportWarnings.add(file);msg("transport","主分支数据暂不可取，以下部分内容使用站内发布快照。请核对各区域显示的日期。");}
  }
  if(!res)res=await remote(fallback);
  // Invalid JSON or a malformed remote schema is never replaced with a silently older ranking.
  const data=await res.json();return {data,base};
}
function validDay(x,d){
  if(!x||!datere.test(x.D)||(d&&x.D!==d)||!["READY","EMPTY","BACKTEST","DATA_PENDING"].includes(x.status))throw Error("日期或榜单状态无法核验");
  if(x.status==="DATA_PENDING"){if(x.rows!=null&&(!Array.isArray(x.rows)||x.rows.length))throw Error("待数据状态包含冲突的排名");return {...x,rows:[]};}
  if(!Array.isArray(x.rows)||(x.status==="EMPTY"&&x.rows.length)||(x.status==="READY"&&!x.rows.length))throw Error("榜单数量与状态不符");
  const codes=new Set(),ranks=new Set(),profit=new Set();
  for(const r of x.rows){
    if(!r||typeof r.code!=="string"||!r.code||codes.has(r.code)||!Number.isInteger(r.promotion_rank)||!Number.isInteger(r.profit_rank)||!num(r.promotion_probability)||r.promotion_probability<0||r.promotion_probability>1||!num(r.profit_score))throw Error("排名行数据不完整");
    codes.add(r.code);ranks.add(r.promotion_rank);profit.add(r.profit_rank);
  }
  for(let i=1;i<=x.rows.length;i++)if(!ranks.has(i)||!profit.has(i))throw Error("双榜名次不连续");
  return x;
}
function nav(d){
  const displayDates=[...new Set([...dates,...[latestD,d].filter(x=>datere.test(x))])].sort();
  opts($("datePicker"),displayDates.slice().reverse().map(x=>[x,date(x)]),d||"");$("datePicker").disabled=!displayDates.length;
  const i=displayDates.indexOf(d);$("prev").disabled=i<1;$("next").disabled=i<0||i>=displayDates.length-1;
  $("prev").onclick=()=>navigate(displayDates[i-1]);$("next").onclick=()=>navigate(displayDates[i+1]);
}
function navigate(d,replace=false){
 const u=new URL(location.href);if(d)u.searchParams.set("d",d);else u.searchParams.delete("d");if(replace)history.replaceState(null,"",u);else history.pushState(null,"",u); loadDay(d||"",!d);
}
function drawRank(){
 const body=$("rankBody");body.replaceChildren(); const rows=day?.rows||[];const field=sort+"_rank";
 $("byPromo").setAttribute("aria-pressed",String(sort==="promotion"));$("byProfit").setAttribute("aria-pressed",String(sort==="profit"));
 const term=$("search").value.trim().toLowerCase(),lst=rows.filter(r=>(!$("onlyTen").checked||r[field]<=10)&&(!term||((r.name||"")+" "+r.code).toLowerCase().includes(term))).sort((a,b)=>a[field]-b[field]);
 const observed=new Map((stats?.daily?.find(s=>s.D===day?.D)?.observations||[]).map(r=>[r.code,r.promoted]));
 function badge(tr,n,kind,prefix,value,sign){
  const td=cell(tr);td.className="rankCol";
  const tag=el("span",String(n));tag.className="rankBadge "+kind;
  tag.setAttribute("aria-label",prefix+"第 "+n+" 名");td.append(tag);
  const score=el("span",pct(value,sign));if(sign)direction(score,value);score.classList.add("phoneMetric");td.append(score);
 }
 for(const r of lst){
  const tr=el("tr"),code=cell(tr,r.code);code.className="codeCol ticker";
  const stock=cell(tr);stock.className="nameCol";
  const name=el("span",r.name||"名称未提供");name.className="stock";
  const phone=el("span",r.code);phone.className="phoneCode";stock.append(name,phone);
  badge(tr,r.promotion_rank,"promotionBadge","晋级",r.promotion_probability,false);
  cell(tr,pct(r.promotion_probability)).className="metricCol";
  badge(tr,r.profit_rank,"profitBadge","盈利",r.profit_score,true);
  const value=cell(tr,pct(r.profit_score,true));direction(value,r.profit_score);value.classList.add("metricCol");
  const obs=observed.get(r.code),result=cell(tr,obs===true?"已封二板":obs===false?"未封二板":"待核验");result.className="resultCol"+(obs==null?" unverified":"");body.append(tr);
 }
 const filtered=rows.length>0&&($("onlyTen").checked||Boolean(term));
 set("rowCount",filtered?" · 显示 "+lst.length+" 只":"");visible("rowCount",filtered);
 visible("rankTable",!!lst.length);
 msg("rankEmpty",lst.length?"":rows.length?"没有符合当前筛选条件的股票。":day?.status==="EMPTY"?"上游已确认，当日合格首板为 0 只。":day?.status==="DATA_PENDING"?"本交易日上游数据尚未齐备，暂无可核验名单。":day?.status==="BACKTEST"?"该历史回放未列出候选。":"暂无可核验榜单。");
}
function paint(d=null){
 const curr=day?.D||d;set("D",date(curr));set("T",date(day?.T));set("U",date(day?.U));set("rankDate","D 日 "+date(curr));
 const stamp=day?.frozen_at&&new Date(day.frozen_at);
 const showStamp=stamp instanceof Date&&Number.isFinite(stamp.getTime())&&day.status==="READY";
 set("freezeTime",showStamp?"冻结 "+new Intl.DateTimeFormat("sv-SE",{timeZone:"Asia/Shanghai",month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",hourCycle:"h23"}).format(stamp).replaceAll("−","-"):"");
 visible("freezeTime",showStamp);
 set("headDates","D 日收盘研究 · 沪深主板一进二");
 const label={READY:"正式前瞻",BACKTEST:"历史回放",EMPTY:"已确认空池",DATA_PENDING:"上游待齐"}[day?.status]||"未取得数据";
 set("status",label);$("status").className="badge"+(day?.status==="READY"||day?.status==="EMPTY"?"":" warn");
 set("poolCount",day&&day.status!=="DATA_PENDING"?day.rows.length+" 只首板":"数量待核实");
 set("summaryTitle",day?{READY:"晋级榜与盈利排序已生成",EMPTY:"当日无合格首板",DATA_PENDING:"当日数据待核实",BACKTEST:"历史研究回放 · 全首板名单"}[day.status]:"尚未取得当日榜单");
 set("summaryNote",[day?.note||"",day?.status==="BACKTEST"?"回放不计入正式影子账户。":""].filter(Boolean).join(" ")||"每个名次对应当日排序。盈亏按账本实际结算状态显示。");
 const prov=$("provenance");prov.replaceChildren(el("span","模型 "+(day?.model_version||"待核实")+" · "));
 if(/^[a-f0-9]{40}$/i.test(day?.upstream_sha||"")){const a=el("a","上游 "+day.upstream_sha.slice(0,9));a.href="https://github.com/njedu2023-prog/a-share-top3-data/tree/"+day.upstream_sha;a.rel="noopener noreferrer";a.target="_blank";prov.append(a);}else prov.append(el("span","上游版本待核实"));
 if(day?.as_of)prov.append(el("span"," · 数据截至 "+day.as_of));nav(curr);drawRank();
}
async function loadDay(d,wantLatest){
 const id=++requestId;day=null;paint(d);$("daySource").removeAttribute("href");set("summaryTitle","正在读取榜单");msg("rankEmpty","正在读取榜单…");
 if(d&&!datere.test(d)){set("summaryTitle","无效的历史日期");msg("rankEmpty","请选择历史日期或刷新最新名单。");return;}
 try{const out=await read(wantLatest||!d?"latest.json":"days/"+d+".json");if(id!==requestId)return;const x=validDay(out.data,d||null);day=x;if(wantLatest||!d)latestD=x.D;$("daySource").href=out.base;paint(d);}
 catch(e){if(id!==requestId)return;day=null;paint(d);set("summaryTitle","榜单读取或校验失败");msg("rankEmpty",(e.message||"读取失败")+"。请稍后刷新，当前未显示其他日期的名单。");}
}
function drawAccounts(){
 const body=$("accountBody");body.replaceChildren();for(const a of accounts){const tr=el("tr");const bt=el("button","盈"+a.rank);bt.className="acctLink";bt.onclick=()=>{selectRank(a.rank);location.hash="ledger";};cell(tr).append(bt);cell(tr,fixed(a.initial_cash));cell(tr,fixed(a.cash));direction(cell(tr,fixed(a.realized_pnl)),a.realized_pnl);cell(tr,fixed(a.nav));direction(cell(tr,num(a.return_pct)?pct(a.return_pct/100,true):"待核实"),a.return_pct);body.append(tr);}
 msg("accountsNote",accounts.length?"":accountError||"暂无已发布账户。");drawLedger();
}
const stateName={SKIPPED_OCCUPIED:"已有持仓，本席跳过",PRIOR_EVIDENCE_MISSING:"前序交易待核验",CALENDAR_PENDING:"交易日历待核实",ENTRY_UNKNOWN:"竞价成交待核验",EXIT_UNKNOWN:"退出待核验",HELD_BLOCKED:"暂不可卖，持仓顺延",NO_LOT:"不足一手",CASH:"现金",PENDING_T:"待买入",PENDING_ENTRY:"待买入",PENDING_BUY:"待买入",PENDING_EXIT:"待退出",OPEN:"持仓",CLOSED:"已平仓",SETTLED:"已结算",NO_FILL:"未买入",SKIPPED:"跳过",NO_CANDIDATE:"当日无该名次",MISSING_MARK:"估值待核实",UNRESOLVED:"待核验",OPEN_LIMIT_UP:"开盘涨停未买",T_OPEN_LIMIT_UP:"开盘涨停未买",OPEN_EVIDENCE_MISSING:"买入证据缺失",EXIT_EVIDENCE_MISSING:"退出证据缺失",BLOCKED:"资金或持仓占用",SKIP_OCCUPIED:"持仓占用"};
function stateLabel(s){return stateName[s]||s||"待核实";}
function selectRank(n){rank=n;$("slot").value=String(n);$("month").value="";drawLedger();}
function drawLedger(){
 const a=accounts.find(x=>x.rank===rank),hist=tab==="history";set("ledgerTitle","盈"+rank+" · 模拟账本");
 set("slotSummary",a?"每个账户独立记账 · 期初 "+fixed(a.initial_cash)+" 元 · 可用现金 "+fixed(a.cash)+" 元 · 状态 "+stateLabel(a.status):accountError||"该名次账本暂未取得。");
 $("tradeTab").setAttribute("aria-pressed",String(!hist));$("historyTab").setAttribute("aria-pressed",String(hist));
 const items=Array.isArray(a?.[tab])?a[tab].slice().sort((x,y)=>order(y.date||y.D,x.date||x.D)):[];
 const getMonth=x=>String(x.date||x.D||"").slice(0,6), available=[...new Set(items.map(getMonth).filter(m=>/^\d{6}$/.test(m)))].sort().reverse(), present=$("month").value;
 opts($("month"),[["","全部月份"],...available.map(v=>[v,v.slice(0,4)+"-"+v.slice(4)])],available.includes(present)?present:"");
 const rows=items.filter(x=>!$("month").value||getMonth(x)===$("month").value);
 const trh=el("tr");for(const h of hist?["日期","可用现金","已实现盈亏","净资产","状态"]:["D 信号日","股票","状态","T 竞价日","计划退出日","数量（股）","买入价","实际卖出时间","卖出价","净盈亏（元）","净收益"]){trh.append(el("th",h));}$("detailHead").replaceChildren(trh);
 const tb=$("detailBody");tb.replaceChildren();for(const t of rows){const tr=el("tr");
  if(hist){cell(tr,date(t.date));cell(tr,fixed(t.cash));direction(cell(tr,fixed(t.realized_pnl)),t.realized_pnl);cell(tr,fixed(t.nav));cell(tr,stateLabel(t.status));}
  else{cell(tr,date(t.D));cell(tr,[t.name,t.code].filter(Boolean).join(" ")||"—");cell(tr,stateLabel(t.status));cell(tr,date(t.T));cell(tr,date(t.U));cell(tr,num(t.qty)?String(t.qty):"—");cell(tr,num(t.buy_price)?fixed(t.buy_price):"—");cell(tr,t.sell_date?[date(t.sell_date),t.sell_time].filter(Boolean).join(" "):"—");cell(tr,num(t.sell_price)?fixed(t.sell_price):"—");direction(cell(tr,fixed(t.pnl)),t.pnl);direction(cell(tr,pct(t.net_return,true)),t.net_return);}
 tb.append(tr);}navChart(hist?rows.slice().reverse():[]);msg("detailNote",rows.length?"":accountError||"该名次在当前范围内暂无"+(hist?"已发布的净值历史。":"交易记录。"));
}
function navChart(rows){
 const host=$("navChart");const vals=rows.filter(r=>num(r.nav));host.replaceChildren();host.hidden=vals.length<2;if(host.hidden)return;
 const svg=(tag,attrs={})=>{const s=document.createElementNS("http://www.w3.org/2000/svg",tag);for(const [k,v] of Object.entries(attrs))s.setAttribute(k,String(v));return s;};
 const lo=Math.min(...vals.map(r=>r.nav)),hi=Math.max(...vals.map(r=>r.nav)),range=hi-lo;
 const chart=svg("svg",{viewBox:"0 0 610 115",role:"img","aria-label":"盈"+rank+"账户净资产变化，从"+date(rows[0].date)+"至"+date(rows.at(-1).date)});
 const y=v=>range?80-65*(v-lo)/range:48,x=i=>8+i*594/Math.max(1,rows.length-1); const path=[];let connected=false;
 for(let i=0;i<rows.length;i++){const v=rows[i].nav;if(!num(v)){connected=false;continue;}path.push((connected?"L":"M")+x(i)+" "+y(v));connected=true;chart.append(svg("circle",{cx:x(i),cy:y(v),r:1.3,fill:"#116b5a"}));}
 chart.append(svg("path",{d:path.join(" "),fill:"none",stroke:"#116b5a","stroke-width":2}));
 const title=el("strong","盈"+rank+" · 净资产");const desc=el("p",date(rows[0].date)+" 至 "+date(rows.at(-1).date)+" · 最低 "+fixed(lo)+" 元 · 最高 "+fixed(hi)+" 元，估值未知处留空。");host.append(title,chart,desc);
}
function renderPromotion(s){
 $("statsBody").replaceChildren();const a=Array.isArray(s?.by_rank)?s.by_rank:[];set("statsDate",s?.as_of?"截至 "+date(s.as_of):"正式前瞻样本");
 for(const r of a){if(!Number.isInteger(r.rank)||r.rank<1)continue;const tr=el("tr");cell(tr,"晋"+r.rank);for(const f of ["signals","known","promoted"])cell(tr,num(r[f])?r[f]:"待核实");cell(tr,r.known>0?pct(r.rate):"待核验");$("statsBody").append(tr);}
 msg("statsNote",s?(a.some(r=>r.known>0)?"":"正式名单尚无可核验的次日结果。"):"晋级统计暂不可用。");
}
async function loadSupplement(){
 const [h,l,s]=await Promise.allSettled(["history.json","ledger.json","promotion.json"].map(read));
 if(h.status==="fulfilled"&&Array.isArray(h.value.data.dates)){dates=[...new Set(h.value.data.dates.filter(d=>typeof d==="string"&&datere.test(d)))].sort();nav(day?.D||new URL(location).searchParams.get("d"));}
 else{dates=[];nav(day?.D);msg("transport","历史索引暂不可用。最新名单和累计账本各自标明数据日期。");}
 if(l.status==="fulfilled"&&Array.isArray(l.value.data.accounts)){const v=l.value.data,ac=v.accounts.slice().sort((x,y)=>x.rank-y.rank);
  if(ac.length===10&&ac.every((r,i)=>r.rank===i+1)){accounts=ac;accountError="";set("ledgerDate","截至 "+date(v.as_of));}
  else{accounts=[];accountError="账本名次不完整，暂不展示累计收益。";set("ledgerDate","待核验");}
 }else{accounts=[];accountError="账本文件暂不可用。";set("ledgerDate","待核验");}drawAccounts();
 stats=s.status==="fulfilled"?s.value.data:null;renderPromotion(stats);if(day)drawRank();
}
$("datePicker").onchange=e=>navigate(e.target.value);$("refresh").onclick=()=>{dates=[];latestD=null;accounts=[];accountError="正在刷新账本";drawAccounts();msg("transport","");transportWarnings.clear();navigate("",true);loadSupplement();};
$("byPromo").onclick=()=>{sort="promotion";drawRank();};$("byProfit").onclick=()=>{sort="profit";drawRank();};$("onlyTen").onchange=drawRank;$("search").oninput=drawRank;
opts($("slot"),Array.from({length:10},(_,i)=>[String(i+1),"盈"+(i+1)]),"1");$("slot").onchange=e=>selectRank(Number(e.target.value));
$("historyTab").onclick=()=>{tab="history";$("month").value="";drawLedger();};$("tradeTab").onclick=()=>{tab="trades";$("month").value="";drawLedger();};$("month").onchange=drawLedger;
function highlight(){const hash=location.hash||"#rankings";document.querySelectorAll(".workspace a").forEach(a=>{const active=a.hash===hash;a.classList.toggle("active",active);if(active)a.setAttribute("aria-current","location");else a.removeAttribute("aria-current");});}
addEventListener("hashchange",highlight);addEventListener("popstate",()=>{const d=new URL(location).searchParams.get("d")||"";loadDay(d,!d);highlight();});
if(launchAt.searchParams.get("view")==="paper-account"&&!location.hash)location.hash="ledger";highlight(); const d=launchAt.searchParams.get("d")||"";loadDay(d,!d);loadSupplement();
})();
