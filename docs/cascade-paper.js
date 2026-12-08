/* Account overview and per-rank paper ledger share one validated ledger snapshot. */
"use strict";
(()=>{
const {$,el,set,date,num,fixed,pct,direction,cell,msg,opts,order,read}=window.DC30View;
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
 for(const account of accounts){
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
  cell(tr,fixed(account.initial_cash));
  cell(tr,fixed(account.cash));
  direction(cell(tr,fixed(account.realized_pnl)),account.realized_pnl);
  cell(tr,fixed(account.nav));
  direction(cell(tr,num(account.return_pct)?pct(account.return_pct/100,true):"待核实"),account.return_pct);
  body.append(tr);
 }
 let lastExit="尚无已平仓交易";
 if(totalClosed){
  lastExit=completeDates?date(lastSellDate)+" "+(completeTime?lastSellTime:"时刻待核验"):"待核验";
 }
 set("accountPeriod","统计起始信号日 "+(firstSignal?date(firstSignal):"尚无信号记录")+"　·　最近平仓时间（北京时间） "+lastExit+"　·　合计已平仓 "+totalClosed+" 笔");
 msg("accountsNote","");
}
const stateName={SKIPPED_OCCUPIED:"已有持仓，本席跳过",PRIOR_EVIDENCE_MISSING:"前序交易待核验",CALENDAR_PENDING:"交易日历待核实",ENTRY_UNKNOWN:"竞价成交待核验",EXIT_UNKNOWN:"退出待核验",HELD_BLOCKED:"暂不可卖，持仓顺延",NO_LOT:"不足一手",CASH:"现金",PENDING_T:"待买入",PENDING_ENTRY:"待买入",PENDING_BUY:"待买入",PENDING_EXIT:"待退出",OPEN:"持仓",CLOSED:"已平仓",SETTLED:"已结算",NO_FILL:"未买入",SKIPPED:"跳过",NO_CANDIDATE:"当日无该名次",MISSING_MARK:"估值待核实",UNRESOLVED:"待核验",OPEN_LIMIT_UP:"开盘涨停未买",T_OPEN_LIMIT_UP:"开盘涨停未买",OPEN_EVIDENCE_MISSING:"买入证据缺失",EXIT_EVIDENCE_MISSING:"退出证据缺失",BLOCKED:"资金或持仓占用",SKIP_OCCUPIED:"持仓占用"};
function stateLabel(s){return stateName[s]||s||"待核实";}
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
  $("month").value="";drawLedger();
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
 set("slotSummary",a?"每个账户独立记账 · 期初 "+fixed(a.initial_cash)+" 元 · 可用现金 "+fixed(a.cash)+" 元 · 状态 "+stateLabel(a.status):accountError||"该名次账本暂未取得。");
 $("tradeTab").setAttribute("aria-pressed",String(!hist));$("historyTab").setAttribute("aria-pressed",String(hist));
 const items=Array.isArray(a?.[tab])?a[tab].slice().sort((x,y)=>order(y.date||y.D,x.date||x.D)):[];
 const getMonth=x=>String(x.date||x.D||"").slice(0,6), available=[...new Set(items.map(getMonth).filter(m=>/^\d{6}$/.test(m)))].sort().reverse(), present=$("month").value;
 opts($("month"),[["","全部月份"],...available.map(v=>[v,v.slice(0,4)+"-"+v.slice(4)])],available.includes(present)?present:"");
 const rows=items.filter(x=>!$("month").value||getMonth(x)===$("month").value);
 const trh=el("tr");for(const h of hist?["日期","可用现金","已实现盈亏","净资产","状态"]:["D 信号日","代码 · 名称","状态","T 竞价日","计划退出日","数量（股）","买入价","实际卖出时间","卖出价","净盈亏（元）","净收益"]){trh.append(el("th",h));}$("detailHead").replaceChildren(trh);
 const tb=$("detailBody");tb.replaceChildren();for(const t of rows){const tr=el("tr");
  if(hist){cell(tr,date(t.date));cell(tr,fixed(t.cash));direction(cell(tr,fixed(t.realized_pnl)),t.realized_pnl);cell(tr,fixed(t.nav));cell(tr,stateLabel(t.status));}
  else{cell(tr,date(t.D));cell(tr,[t.code,t.name].filter(Boolean).join(" ")||"—").className="ledgerStock";cell(tr,stateLabel(t.status));cell(tr,date(t.T));cell(tr,date(t.U));cell(tr,num(t.qty)?String(t.qty):"—");cell(tr,num(t.buy_price)?fixed(t.buy_price):"—");cell(tr,t.sell_date?[date(t.sell_date),t.sell_time].filter(Boolean).join(" "):"—");cell(tr,num(t.sell_price)?fixed(t.sell_price):"—");direction(cell(tr,fixed(t.pnl)),t.pnl);direction(cell(tr,pct(t.net_return,true)),t.net_return);}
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
async function init(){
 if(!overview){
   initRankTabs();
   $("historyTab").onclick=()=>{tab="history";$("month").value="";drawLedger();};
   $("tradeTab").onclick=()=>{tab="trades";$("month").value="";drawLedger();};$("month").onchange=drawLedger;
 }
 try{
  const {data:v}=await read("ledger.json");
  const ac=Array.isArray(v?.accounts)?v.accounts.slice().sort((a,b)=>a.rank-b.rank):[];
  if(ac.length!==10||!ac.every((r,i)=>r?.rank===i+1))throw Error("账户名次不完整");
  if(overview&&!ac.every(a=>Array.isArray(a.trades)))throw Error("交易明细不完整");
  accounts=ac;set("ledgerDate",(overview?"账本截至 ":"截至 ")+date(v.as_of));
 } catch(e){accounts=[];accountError="暂不能核验模拟账本，请稍后刷新。";set("ledgerDate","待核验");}
 if(overview)drawAccounts();else drawLedger();
}
init();
})();
