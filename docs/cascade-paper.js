/* Account overview and per-rank paper ledger share one validated ledger snapshot. */
"use strict";
(()=>{
const {$,el,set,date,num,fixed,pct,direction,cell,msg,opts,order,read}=window.DC30View;
const {cards,box,signed}=DC30Stats;
const closedState=s=>s==="CLOSED"||s==="SETTLED";
function tally(list,key){return list.every(x=>num(x[key]))?list.reduce((n,x)=>n+x[key],0):null;}
const PNL_BASE_YUAN=100_000;
const overview=document.body.dataset.page==="accounts";
let accounts=[],accountError="",tab="trades",rank=1;
function drawAccounts(){
 const body=$("accountBody");
 body.replaceChildren();
 if(!accounts.length){
  set("accountPeriod","统计区间待核验");
  msg("accountsNote",accountError||"暂无已发布账户。");
  return;
 }
 let firstSignal="", lastSellDate="", lastSellTime="", totalClosed=0;
 let completeDates=true, completeTime=true;
 const mode=$("accountOrder").value;
 const sorted=accounts.slice().sort((a,b)=>mode==="rank"?a.rank-b.rank:!num(a.realized_pnl)||!num(b.realized_pnl)?Number(num(b.realized_pnl))-Number(num(a.realized_pnl)):(mode==="asc"?1:-1)*(a.realized_pnl-b.realized_pnl)||a.rank-b.rank);
 const max=Math.max(0,...accounts.map(a=>num(a.realized_pnl)?Math.abs(a.realized_pnl):0));
 for(const account of sorted){
  let closed=0;
  for(const trade of account.trades){
   if(/^\d{8}$/.test(trade.D)&&(!firstSignal||trade.D<firstSignal))firstSignal=trade.D;
   if(trade.status!=="CLOSED"&&trade.status!=="SETTLED")continue;
   closed++;
   if(!/^\d{8}$/.test(trade.sell_date)){completeDates=false;continue;}
   if(trade.sell_date<lastSellDate)continue;
   if(trade.sell_date>lastSellDate){
    lastSellDate=trade.sell_date;
    lastSellTime="";
    completeTime=true;
   }
   if(!/^(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d)?$/.test(trade.sell_time)){completeTime=false;continue;}
   const clock=trade.sell_time.length===5?trade.sell_time+":00":trade.sell_time;
   if(clock>lastSellTime)lastSellTime=clock;
  }
  totalClosed+=closed;
  const tr=el("tr"), link=el("a","盈"+account.rank);
  link.className="acctLink";
  link.href="./ledger.html?rank="+account.rank;
  link.setAttribute("aria-label","打开盈"+account.rank+"的模拟账本");
  cell(tr).append(link);
  cell(tr,String(closed));
  cell(tr,String(account.open_count??"—"));
  cell(tr,fixed(account.ticket_budget)).className="budgetCol";
  const value=account.realized_pnl;
  const ratio=el("strong",pct(num(value)?value/PNL_BASE_YUAN:null,true));
  direction(ratio,value);cell(tr).append(ratio);
  const money=cell(tr);direction(money,value);money.classList.add("moneyCell");
  const wrap=box("span","pnlWrap"),axis=box("span","pnlAxis");
  axis.setAttribute("aria-hidden","true");
  if(!num(value))axis.style.visibility="hidden";
  else if(value!==0){
   const share=Math.abs(value)/max;
   const fill=box("i","pnlFill "+(value>0?"gain":"loss")+(share<0.05?" small":""));
   fill.style.width=(50*share)+"%";axis.append(fill);
  }
  wrap.append(axis,box("span","pnlAmount",signed(value)));money.append(wrap);
  body.append(tr);
 }
 let lastExit="尚无已平仓交易";
 if(totalClosed){
  lastExit=completeDates?date(lastSellDate)+" "+(completeTime?lastSellTime:"时刻待核验"):"待核验";
 }
 set("accountPeriod","统计起始信号日 "+(firstSignal?date(firstSignal):"尚无信号记录")+"　·　最近平仓时间（北京时间） "+lastExit+"　·　合计已平仓 "+totalClosed+" 笔");
 const pnl=tally(accounts,"realized_pnl"),opened=tally(accounts,"open_count");
 const deals=accounts.flatMap(a=>a.trades.filter(t=>closedState(t.status))),verified=deals.filter(t=>num(t.pnl));
 const won=verified.filter(t=>t.pnl>0).length, budget=accounts[0].ticket_budget;
 cards([["累计已实现净盈亏",signed(pnl),"元 · 合计十个模拟账户",pnl],["已平仓",String(totalClosed),"笔 · 已完成退出"],["当前持仓",opened==null?"待核实":String(opened),"笔 · "+(num(budget)&&accounts.every(a=>a.ticket_budget===budget)?"每笔预算 "+fixed(budget)+" 元":"逐笔独立预算")],["已平仓胜率",verified.length?pct(won/verified.length):"—",won+" 笔盈利 / "+verified.length+" 笔盈亏已核实"]]);
 msg("accountsNote","");
}
const stateName={SKIPPED_OCCUPIED:"已有持仓，本席跳过",PRIOR_EVIDENCE_MISSING:"前序交易待核验",CALENDAR_PENDING:"交易日历待核实",ENTRY_UNKNOWN:"竞价成交待核验",EXIT_UNKNOWN:"退出待核验",HELD_BLOCKED:"暂不可卖，持仓顺延",NO_LOT:"不足一手",CASH:"现金",PENDING_T:"待买入",PENDING_ENTRY:"待买入",PENDING_BUY:"待买入",PENDING_EXIT:"待退出",OPEN:"持仓",CLOSED:"已平仓",SETTLED:"已结算",NO_FILL:"未买入",SKIPPED:"跳过",NO_CANDIDATE:"当日无该名次",MISSING_MARK:"估值待核实",UNRESOLVED:"待核验",OPEN_LIMIT_UP:"开盘涨停未买",T_OPEN_LIMIT_UP:"开盘涨停未买",OPEN_EVIDENCE_MISSING:"买入证据缺失",EXIT_EVIDENCE_MISSING:"退出证据缺失",BLOCKED:"资金或持仓占用",SKIP_OCCUPIED:"持仓占用"};
function stateLabel(s){return stateName[s]||s||"待核实";}
function statusGroup(s){
 if(closedState(s))return "closed";
 if(["OPEN","PENDING_EXIT","HELD_BLOCKED"].includes(s))return "open";
 if(["PENDING_T","PENDING_ENTRY","PENDING_BUY"].includes(s))return "waiting";
 if(["NO_FILL","NO_LOT","SKIPPED","SKIPPED_OCCUPIED","NO_CANDIDATE","CASH"].includes(s))return "cash";
 return "unknown";
}
const categories={closed:"已平仓",open:"持仓及待退出",waiting:"待买入",cash:"未买入或跳过",unknown:"待核验"};
function detailsCell(row,t){
 const c=cell(row);c.className="factsCell";const panel=el("details");panel.className="tradeFacts";
 const sum=el("summary","交易明细");sum.setAttribute("aria-label","查看"+(t.name||t.code||"该笔")+"交易明细");panel.append(sum);
 const list=el("dl");
 for(const [key,val] of [["盈利模型",window.DC30View.modelName(t.freeze?.model_version)],["竞价买入日",date(t.T)],["计划退出",date(t.U)+" "+(t.planned_exit_clock||"")],["数量（股）",num(t.qty)?String(t.qty):"—"],["买入价",num(t.buy_price)?fixed(t.buy_price):"—"],["实际模拟卖出",[t.sell_date?date(t.sell_date):"—",t.sell_time].filter(Boolean).join(" ")],["卖出价",num(t.sell_price)?fixed(t.sell_price):"—"]])list.append(el("dt",key),el("dd",val));
 panel.append(list);
 if(/^\d{8}$/.test(t.D)){const a=el("a","查看当日双榜 ↗");a.href="./index.html?d="+t.D+"#rankings";panel.append(a);}
 c.append(panel);
}
function urlRank(){
 const value=new URL(location.href).searchParams.get("rank");
 return /^(?:[1-9]|10)$/.test(value||"")?Number(value):1;
}
function markRank(focus=false){
 const strip=$("rankTabs"), active=$("rankTab"+rank);
 for(const btn of strip.children){
  const on=btn===active;btn.setAttribute("aria-selected",String(on));btn.tabIndex=on?0:-1;
 }
 $("rankPanel").setAttribute("aria-labelledby",active.id);
 if(focus)active.focus({preventScroll:true});
 const a=active.getBoundingClientRect(),box=strip.getBoundingClientRect();
 if(a.left<box.left)strip.scrollLeft+=a.left-box.left-4;
 else if(a.right>box.right)strip.scrollLeft+=a.right-box.right+4;
}
function selectRank(n,updateUrl=true,focus=false){
 if(n!==rank){
  rank=n;
  if(updateUrl){const u=new URL(location.href);u.searchParams.set("rank",String(n));history.pushState(null,"",u);}
  $("month").value="";$("tradeState").value="";drawLedger();
 }
 markRank(focus);
}
function initRankTabs(){
 rank=urlRank();
 const strip=$("rankTabs");
 for(let n=1;n<=10;n++){
  const b=el("button","盈"+n);b.type="button";b.id="rankTab"+n;
  b.setAttribute("role","tab");b.setAttribute("aria-controls","rankPanel");b.onclick=()=>selectRank(n);
  b.onkeydown=e=>{
   let next;
   if(e.key==="ArrowRight")next=n%10+1;else if(e.key==="ArrowLeft")next=(n+8)%10+1;
   else if(e.key==="Home")next=1;else if(e.key==="End")next=10;else return;
   e.preventDefault();selectRank(next,true,true);
  };
  strip.append(b);
 }
 markRank();
 addEventListener("popstate",()=>selectRank(urlRank(),false,strip.contains(document.activeElement)));
}
function drawLedger(){
 const a=accounts.find(x=>x.rank===rank),hist=tab==="history";set("ledgerTitle","盈"+rank+" · 模拟账本");
 const deals=a?.trades||[],closed=deals.filter(t=>closedState(t.status));
 if(a)cards([["已实现净盈亏",signed(a.realized_pnl),"元 · 盈"+rank+" 累计",a.realized_pnl],["当前持仓",String(a.open_count??"待核实"),"笔 · 可同时持有多笔"],["已平仓",String(closed.length),"笔 · 已完成模拟退出"],["每笔预算",num(a.ticket_budget)?fixed(a.ticket_budget):"待核实","元 · 每次入选独立计算"]]);
 else $("metrics").replaceChildren();
 set("slotSummary",a?"盈"+rank+" 的概览统计全部月份。明细可按月份查看，逐笔记录按 D 信号日归属。":accountError||"该名次账本暂未取得。");
 $("stateWrap").hidden=hist;
 $("tradeTab").setAttribute("aria-pressed",String(!hist));$("historyTab").setAttribute("aria-pressed",String(hist));
 const items=Array.isArray(a?.[tab])?a[tab].slice().sort((x,y)=>order(y.date||y.D,x.date||x.D)):[];
 const getMonth=x=>String(x.date||x.D||"").slice(0,6), available=[...new Set(items.map(getMonth).filter(m=>/^\d{6}$/.test(m)))].sort().reverse(), present=$("month").value;
 opts($("month"),[["","全部月份"],...available.map(v=>[v,v.slice(0,4)+"-"+v.slice(4)])],available.includes(present)?present:"");
 const filteredMonth=items.filter(x=>!$("month").value||getMonth(x)===$("month").value);
 const filter=$("tradeState"),saved=filter.value;
 const groups=new Set(deals.map(t=>statusGroup(t.status)));
 opts(filter,[["","全部状态"],...Object.entries(categories).filter(([v])=>groups.has(v))],groups.has(saved)?saved:"");
 const rows=filteredMonth.filter(t=>hist||!filter.value||statusGroup(t.status)===filter.value);
 const labels=hist?["日期","持仓笔数","累计已实现净盈亏（元）"]:["D 信号日","股票","状态","计划退出日","净盈亏（元）","净收益","明细"];
 const trh=el("tr");for(const h of labels)trh.append(el("th",h));if(!hist)trh.children[1].className="stockHead";$("detailHead").replaceChildren(trh);
 $("tradeTable").classList.toggle("statsTrade",!hist);
 const tb=$("detailBody");tb.replaceChildren();for(const t of rows){const tr=el("tr");
  if(hist){cell(tr,date(t.date));cell(tr,String(t.open_count??"—"));direction(cell(tr,signed(t.realized_pnl)),t.realized_pnl);}
  else{cell(tr,date(t.D));const stock=cell(tr,t.name||"—");stock.className="stockCell";window.DC30View.markDualTopTen(stock,t.rank,t.promotion_rank);stock.append(box("small","subLine",t.code||"—"));
   const g=statusGroup(t.status),sc=cell(tr);sc.className="stateCell";sc.append(box("span","statusTag "+(g==="waiting"||g==="unknown"||t.status==="HELD_BLOCKED"?"pending":g),stateLabel(t.status)));
   cell(tr,[date(t.U),t.planned_exit_clock].filter(Boolean).join(" "));const amount=cell(tr,num(t.pnl)?signed(t.pnl):"—");direction(amount,t.pnl);const ret=cell(tr,num(t.net_return)?pct(t.net_return,true):"—");direction(ret,t.net_return);detailsCell(tr,t);
   [...tr.cells].forEach((c,i)=>c.dataset.label=labels[i]);
  }
 tb.append(tr);}navChart(hist?rows.slice().reverse():[]);msg("detailNote",rows.length?"":accountError||"该名次在当前范围内暂无"+(hist?"已发布的盈亏历史。":"交易记录。"));
}
function navChart(rows){
 const host=$("navChart");const vals=rows.filter(r=>num(r.realized_pnl));host.replaceChildren();host.hidden=vals.length<2;if(host.hidden)return;
 const svg=(tag,attrs={})=>{const s=document.createElementNS("http://www.w3.org/2000/svg",tag);for(const [k,v] of Object.entries(attrs))s.setAttribute(k,String(v));return s;};
 const lo=Math.min(...vals.map(r=>r.realized_pnl)),hi=Math.max(...vals.map(r=>r.realized_pnl)),range=hi-lo;
 const chart=svg("svg",{viewBox:"0 0 610 115",role:"img","aria-label":"盈"+rank+"累计已实现净盈亏变化，从"+date(rows[0].date)+"至"+date(rows.at(-1).date)});
 const y=v=>range?80-65*(v-lo)/range:48,x=i=>8+i*594/Math.max(1,rows.length-1); const path=[];let connected=false;
 for(let i=0;i<rows.length;i++){const v=rows[i].realized_pnl;if(!num(v)){connected=false;continue;}path.push((connected?"L":"M")+x(i)+" "+y(v));connected=true;chart.append(svg("circle",{cx:x(i),cy:y(v),r:1.3,fill:"#116b5a"}));}
 chart.append(svg("path",{d:path.join(" "),fill:"none",stroke:"#116b5a","stroke-width":2}));
 const title=el("strong","盈"+rank+" · 累计已实现净盈亏");const desc=el("p",date(rows[0].date)+" 至 "+date(rows.at(-1).date)+" · 最低 "+fixed(lo)+" 元 · 最高 "+fixed(hi)+" 元，仅计已平仓交易。");host.append(title,chart,desc);
}
async function init(){
 if(overview){$("accountOrder").onchange=drawAccounts;}else{
   $("tradeState").onchange=drawLedger;initRankTabs();
   $("historyTab").onclick=()=>{tab="history";$("month").value="";drawLedger();};
   $("tradeTab").onclick=()=>{tab="trades";$("month").value="";drawLedger();};$("month").onchange=drawLedger;
 }
 try{
  const {data:v}=await read("ledger.json");
  const ac=Array.isArray(v?.accounts)?v.accounts.slice().sort((a,b)=>a.rank-b.rank):[];
  if(ac.length!==10||!ac.every((r,i)=>r?.rank===i+1))throw Error("账户名次不完整");
  if(!ac.every(a=>Array.isArray(a.trades)))throw Error("交易明细不完整");
  accounts=ac;set("ledgerDate",(overview?"账本截至 ":"截至 ")+date(v.as_of));
 } catch(e){accounts=[];accountError="暂不能核验模拟账本，请稍后刷新。";set("ledgerDate","待核验");}
 if(overview)drawAccounts();else drawLedger();
}
init();
})();
