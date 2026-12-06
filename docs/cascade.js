/* Ranking homepage. Account data is loaded only by the two standalone account pages. */
"use strict";
(()=>{
const {$,el,set,visible,datere,date,num,pct,direction,cell,msg,opts,read}=window.DC30View;
let day=null,dates=[],latestD=null,sort="profit",stats=null,requestId=0,exitBook=null,exitMode="loading";
function legacy(){
 const u=new URL(location.href), key=u.hash;
 const file=key==="#accounts"?"accounts.html":key==="#ledger"||(!key&&u.searchParams.get("view")==="paper-account")?"ledger.html":null;
 if(!file)return false;
 const dst=new URL(file,location.href),r=u.searchParams.get("rank");
 if(file==="ledger.html"&&/^(?:[1-9]|10)$/.test(r||""))dst.searchParams.set("rank",r);
 location.replace(dst.href);return true;
}
if(legacy())return;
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
const exitLabels=Object.freeze({PENDING:"未到期",NO_FILL:"未成交",DEFERRED:"到期受限",ENTRY_UNKNOWN:"买入待核",EXIT_UNKNOWN:"退出待核",CALENDAR_PENDING:"日期待核"});
function checkedExits(v,ranked){
 if(v?.D!==ranked.D||!datere.test(v.as_of)||v.round_trip_cost!==0.0045||!Array.isArray(v.rows)||v.rows.length!==ranked.rows.length)throw Error("到期数据与名单不符");
 for(const k of ["T","U"])if((v[k]!=null&&!datere.test(v[k]))||(ranked[k]&&v[k]&&v[k]!==ranked[k]))throw Error("到期日历不符");
 const expected=new Set(ranked.rows.map(r=>r.code)), byCode=new Map();
 for(const r of v.rows){
  if(!expected.delete(r?.code))throw Error("到期股票不符");
  if(r.status==="SETTLED"){
   if(!num(r.net_return)||!datere.test(v.T)||!datere.test(v.U)||!(v.D<v.T&&v.T<v.U&&v.U<=v.as_of)||!/^\d{2}:\d{2}$/.test(v.exit_clock))throw Error("到期收益不完整");
  }else if(!Object.hasOwn(exitLabels,r.status)||r.net_return!==null)throw Error("到期状态不符");
  byCode.set(r.code,r);
 }
 return {...v,byCode};
}
async function loadExits(ranked,id){
 if(!ranked.rows.length)return;
 try{const {data,base}=await read("exits/"+ranked.D+".json");if(id!==requestId)return;
  exitBook=checkedExits(data,ranked);exitMode="ready";$("exitSource").href=base;visible("exitSource",true);
  if(!ranked.T&&exitBook.T)set("T",date(exitBook.T));if(!ranked.U&&exitBook.U)set("U",date(exitBook.U));
 }catch{if(id!==requestId)return;exitBook=null;exitMode="missing";}
 drawRank();
}
function exitCell(tr,code){
 const r=exitBook?.byCode.get(code),value=r?.status==="SETTLED"?r.net_return:null;
 const td=cell(tr,num(value)?pct(value,true):r?exitLabels[r.status]:exitMode==="loading"?"读取中":"待核验");
 if(num(value))direction(td,value);else td.className="unverified";td.classList.add("exitCol");
 if(exitBook){td.title="到期日 "+date(exitBook.U)+" · 计划退出 "+(exitBook.exit_clock||"待核实")+" · 数据截至 "+date(exitBook.as_of);}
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
  const tr=el("tr"),stock=cell(tr);stock.className="nameCol";
  const code=el("span",r.code),name=el("span",r.name||"名称未提供");
  code.className="ticker";name.className="stock";stock.append(code," ",name);
  badge(tr,r.profit_rank,"profitBadge","盈利",r.profit_score,true);
  const value=cell(tr,pct(r.profit_score,true));direction(value,r.profit_score);value.classList.add("metricCol");
  badge(tr,r.promotion_rank,"promotionBadge","晋级",r.promotion_probability,false);
  cell(tr,pct(r.promotion_probability)).className="metricCol";
  const obs=observed.get(r.code),result=cell(tr,obs===true?"已封二板":obs===false?"未封二板":"待核验");result.className="resultCol"+(obs==null?" unverified":"");exitCell(tr,r.code);body.append(tr);
 }
 if(rows.length){
  const basis="全池按 T 日竞价模拟买入，T+1 到期退出，已扣 0.45% 往返成本。";
  const t=exitBook?basis+" 到期数据截至 "+date(exitBook.as_of)+"。":exitMode==="missing"?"该日退出数据暂不可核验。":null;
  msg("exitNote",t);
 }else msg("exitNote","");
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
 const id=++requestId;day=null;exitBook=null;exitMode="loading";visible("exitSource",false);$("exitSource").removeAttribute("href");paint(d);$("daySource").removeAttribute("href");set("summaryTitle","正在读取榜单");msg("rankEmpty","正在读取榜单…");
 if(d&&!datere.test(d)){set("summaryTitle","无效的历史日期");msg("rankEmpty","请选择历史日期或刷新最新名单。");return;}
 try{const out=await read(wantLatest||!d?"latest.json":"days/"+d+".json");if(id!==requestId)return;const x=validDay(out.data,d||null);day=x;if(wantLatest||!d)latestD=x.D;$("daySource").href=out.base;paint(d);void loadExits(x,id);}
 catch(e){if(id!==requestId)return;day=null;paint(d);set("summaryTitle","榜单读取或校验失败");msg("rankEmpty",(e.message||"读取失败")+"。请稍后刷新，当前未显示其他日期的名单。");}
}
function renderPromotion(s){
 $("statsBody").replaceChildren();const a=Array.isArray(s?.by_rank)?s.by_rank:[];set("statsDate",s?.as_of?"截至 "+date(s.as_of):"正式前瞻样本");
 for(const r of a){if(!Number.isInteger(r.rank)||r.rank<1)continue;const tr=el("tr");cell(tr,"晋"+r.rank);for(const f of ["signals","known","promoted"])cell(tr,num(r[f])?r[f]:"待核实");cell(tr,r.known>0?pct(r.rate):"待核验");$("statsBody").append(tr);}
 msg("statsNote",s?(a.some(r=>r.known>0)?"":"正式名单尚无可核验的次日结果。"):"晋级统计暂不可用。");
}
async function loadSupplement(){
 const [h,s]=await Promise.allSettled(["history.json","promotion.json"].map(read));
 if(h.status==="fulfilled"&&Array.isArray(h.value.data.dates)){dates=[...new Set(h.value.data.dates.filter(d=>typeof d==="string"&&datere.test(d)))].sort();nav(day?.D||new URL(location).searchParams.get("d"));}
 else{dates=[];nav(day?.D);msg("transport","历史索引暂不可用，请核对当前显示的榜单日期。");}
 stats=s.status==="fulfilled"?s.value.data:null;renderPromotion(stats);if(day)drawRank();
}
$("datePicker").onchange=e=>navigate(e.target.value);$("refresh").onclick=()=>{dates=[];latestD=null;msg("transport","");navigate("",true);loadSupplement();};
$("byPromo").onclick=()=>{sort="promotion";drawRank();};$("byProfit").onclick=()=>{sort="profit";drawRank();};$("onlyTen").onchange=drawRank;$("search").oninput=drawRank;
function highlight(){
 const hash=location.hash||"#rankings";
 document.querySelectorAll(".workspace a").forEach(a=>{const active=a.pathname===location.pathname&&a.hash===hash;a.classList.toggle("active",active);if(active)a.setAttribute("aria-current","location");else a.removeAttribute("aria-current");});
}
addEventListener("hashchange",()=>{if(!legacy())highlight();});
addEventListener("popstate",()=>{if(legacy())return;const d=new URL(location).searchParams.get("d")||"";loadDay(d,!d);highlight();});
highlight();const d=new URL(location).searchParams.get("d")||"";loadDay(d,!d);loadSupplement();
})();
