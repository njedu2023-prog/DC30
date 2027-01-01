/* Ranking homepage. Account data is loaded only by the two standalone account pages. */
"use strict";
(()=>{
const {$,el,set,visible,datere,date,num,pct,direction,cell,msg,opts,read,mx04s,mx04sStart,mx04sBasis,mx04sDetail}=window.DC30View;
let day=null,dates=[],latestD=null,sort="profit",outcomeSort=null,stats=null,industries=new Map(),tCloses=null,requestId=0,exitBook=null,exitMode="loading",expanded=false;
function legacy(){
 const u=new URL(location.href), key=u.hash;
 const file=key==="#method"?"models.html":key==="#promotionStats"?"promotion.html":key==="#accounts"?"accounts.html":key==="#ledger"||(!key&&u.searchParams.get("view")==="paper-account")?"ledger.html":null;
 if(!file)return false;
 const dst=new URL(file,location.href),r=u.searchParams.get("rank");
 if(file==="ledger.html"&&/^(?:[1-9]|10)$/.test(r||""))dst.searchParams.set("rank",r);
 if(file==="models.html"&&datere.test(u.searchParams.get("d")))dst.searchParams.set("d",u.searchParams.get("d"));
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
const exitLabels=Object.freeze({PENDING:"日期待核",NO_FILL:"未成交",DEFERRED:"到期受限",ENTRY_UNKNOWN:"买入待核",EXIT_UNKNOWN:"退出待核",CALENDAR_PENDING:"日期待核"});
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
 try{const {data}=await read("exits/"+ranked.D+".json");if(id!==requestId)return;
  exitBook=checkedExits(data,ranked);exitMode="ready";
  updateDates(ranked.D);
 }catch{if(id!==requestId)return;exitBook=null;exitMode="missing";}
 drawRank();
}
function checkedIndustries(v,ranked){
 const sha=x=>typeof x==="string"&&/^[a-f0-9]{40}$/i.test(x);
 if(v?.D!==ranked.D||!sha(v.upstream_sha)||v.upstream_sha!==ranked.upstream_sha||
    !(v.source_blob===null||sha(v.source_blob))||!Array.isArray(v.rows)||v.rows.length!==ranked.rows.length)
  throw Error("行业与名单不符");
 const expected=new Set(ranked.rows.map(r=>r.code)),byCode=new Map();
 for(const r of v.rows){
  if(!expected.delete(r?.code)||(r.industry!==null&&
     (!v.source_blob||typeof r.industry!=="string"||!r.industry.trim())))throw Error("行业记录无法核验");
  if(r.industry)byCode.set(r.code,r.industry.trim());
 }
 return byCode;
}
let heat = null;
function locateIndustry(name){
 expanded=true;
 drawRank();
 const matches=[...$("rankBody").querySelectorAll(".industryCol button")].filter(btn=>btn.dataset.industry===name);
 if(!matches.length)return;
 matches[0].focus({preventScroll:true});
 matches[0].scrollIntoView({block:"center",inline:"nearest"});
 const rows=matches.map(btn=>btn.closest("tr"));
 rows.forEach(row=>row.classList.add("dc-heat-match"));
 setTimeout(()=>rows.forEach(row=>row.classList.remove("dc-heat-match")),3200);
}
async function loadIndustries(ranked,id){
 if(ranked.status==="DATA_PENDING")return;
 let market=null;
 try{
  const {data}=await read("industries/"+ranked.D+".json");if(id!==requestId)return;
  industries=checkedIndustries(data,ranked);
  market=data.heat;
 }catch{if(id!==requestId)return;industries=new Map();}
 heat=window.DC30Heat?.attach(market,ranked,locateIndustry);
 drawRank();
}
async function loadTCloses(ranked,id){
 if(!ranked.T||!ranked.rows.length)return;
 try{
  const {data:x}=await read("t-close/"+ranked.D+".json");if(id!==requestId)return;
  if(x?.D!==ranked.D||x.T!==ranked.T||!datere.test(x.as_of)||!x.changes||
     !["PENDING","MISSING","OBSERVED"].includes(x.status)||!/^([a-f0-9]{40})$/.test(x.upstream_sha)||
     (x.status==="PENDING")!==(x.T>x.as_of)||
     (x.status==="OBSERVED"?!/^[a-f0-9]{40}$/.test(x.source_blob):x.source_blob!==null)||
     Object.keys(x.changes).length!==ranked.rows.length||
     !ranked.rows.every(r=>Object.hasOwn(x.changes,r.code)&&(x.changes[r.code]===null||
       (x.status==="OBSERVED"&&num(x.changes[r.code])))))throw Error("T 日收盘数据与名单不符");
  tCloses=x;
 }catch{if(id!==requestId)return;tCloses=null;}
 drawRank();
}
const beijingClock=new Intl.DateTimeFormat("sv-SE",{timeZone:"Asia/Shanghai",year:"numeric",month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",hourCycle:"h23"});
function tChange(code){
 const value=tCloses?.changes[code];
 if(num(value))return {value,label:pct(value,true)};
 const clock=beijingClock.format(new Date()).replace(/[^0-9]/g,"");
 const pending=day?.T&&clock<day.T+"1500";
 return {value:null,label:pending?"待收盘":"待核验"};
}
function industryFor(code){return industries.get(code)||"行业待核";}
function resultFor(code){
 const r=exitBook?.byCode.get(code),value=r?.status==="SETTLED"?r.net_return:null;
 const due=exitBook?.U||day?.U, buy=exitBook?.T||day?.T;
 const pendingDate=r?.status==="PENDING"&&datere.test(due)&&datere.test(buy)&&day.D<buy&&buy<due;
 return {value,label:num(value)?pct(value,true):pendingDate?date(due):r?exitLabels[r.status]:exitMode==="loading"?"读取中":"待核验",
  tone:r?.status==="NO_FILL"?"neutral":r?.status==="PENDING"||r?.status==="DEFERRED"?"pending":"missing"};
}
function truth(label,tone){const tag=el("span",label);tag.className="truthBadge "+tone;return tag;}
function exitCell(tr,code){
 const {value,label,tone}=resultFor(code),td=cell(tr);
 if(num(value)){td.textContent=label;direction(td,value);}else td.append(truth(label,tone));
 td.classList.add("exitCol");
 if(exitBook)td.title="到期日 "+date(exitBook.U)+" · 计划退出 "+(exitBook.exit_clock||"待核实")+" · 数据截至 "+date(exitBook.as_of);
}
const measures={close:"T 日涨跌",exit:"T+1 退出收益率"};
const shareFormat=new Intl.NumberFormat("zh-CN",{style:"percent",maximumFractionDigits:2});
function outcomeValue(metric,code){
 if(metric==="close")return tCloses?.changes[code]??null;
 const row=exitBook?.byCode.get(code);
 return row?.status==="SETTLED"?row.net_return:null;
}
function updateShares(metric,rows){
 const box=$(metric+"Shares"),pair=box.querySelector(".sharePair"),empty=box.querySelector(".shareEmpty");
 let up=0,down=0,flat=0,noFill=0,pending=0,deferred=0;
 for(const {code} of rows){
  const v=outcomeValue(metric,code);
  if(num(v)){if(v>0)up++;else if(v<0)down++;else flat++;continue;}
  if(metric==="exit"){
   const state=exitBook?.byCode.get(code)?.status;
   if(state==="NO_FILL")noFill++;else if(state==="PENDING")pending++;else if(state==="DEFERRED")deferred++;
  }else if(tCloses?.status==="PENDING")pending++;
 }
 const total=rows.length,known=up+down+flat,unknown=total-known-pending-noFill-deferred;
 const detail=["全名单 "+total+" 只","上涨 "+up,"下跌 "+down,"持平 "+flat];
 if(noFill)detail.push("未成交 "+noFill);
 if(pending)detail.push((metric==="exit"?"待退出 ":"待收盘 ")+pending);
 if(deferred)detail.push("到期受限 "+deferred);
 if(unknown)detail.push("待核验 "+unknown);
 box.title="占比按全名单计算。"+detail.join(" · ");
 pair.hidden=!known;empty.hidden=!!known;
 empty.textContent="（"+(metric==="exit"&&pending?"待退出":metric==="close"&&pending?"待收盘":noFill===total&&total?"未成交":"待核验")+"）";
 const th=box.closest("th"),active=outcomeSort?.metric===metric;
 if(active)th.setAttribute("aria-sort",outcomeSort.desc?"descending":"ascending");else th.removeAttribute("aria-sort");
 for(const [cls,count,desc] of [["up",up,true],["down",down,false]]){
  const btn=pair.querySelector("."+cls),share=known?shareFormat.format(count/total):"—";
  btn.textContent=(desc?"+":"-")+share;
  const action=desc?"展开全部，涨幅最大在前":"展开全部，跌幅最大在前";
  btn.title=box.title+"。"+action;
  btn.setAttribute("aria-label",measures[metric]+(desc?"上涨":"下跌")+"占比 "+share+"，"+action);
  btn.setAttribute("aria-pressed",String(active&&outcomeSort.desc===desc));
 }
}
function sortByOutcome(metric,desc){
 outcomeSort={metric,desc};expanded=true;drawRank();
}
function visibleRows(){
 const key=sort+"_rank",sorted=(day?.rows||[]).slice().sort((a,b)=>{
  if(outcomeSort){
   const {metric,desc}=outcomeSort,x=outcomeValue(metric,a.code),y=outcomeValue(metric,b.code);
   if(num(x)!==num(y))return num(x)?-1:1;
   if(num(x)&&x!==y)return desc?y-x:x-y;
  }
  return a[key]-b[key];
 });
 return expanded?sorted:sorted.slice(0,10);
}
const observedResults=()=>new Map((stats?.daily?.find(s=>s.D===day?.D)?.observations||[]).map(r=>[r.code,r.promoted]));
const promotionLabel=observed=>observed===true?"已封二板":observed===false?"未封二板":"待核验";
function downloadRows(){
 const rows=visibleRows();if(!day||!rows.length)return;
 const isMX=day.model_version===mx04s;
 const headers=["D 信号日","T 竞价买入日","T+1 退出日","代码","名称","行业","盈利名次",isMX?"参考分（不含席位分工）":"盈利分（预计净收益）","晋级名次","晋级概率","T 日收盘晋级","T 日涨跌","T+1 退出收益率","退出状态","到期数据截至"];
 if(isMX)headers.push("模型版本","席位分工","参考分来源","MX02-C 名次","SD01 对照名次","SD01 预计净收益");
 headers.push("涨停行业","行业热度分值","行业涨停家数");
 const observed=observedResults();
 // Numeric percentages are produced from verified numbers; text cells cannot become spreadsheet formulas.
 const safeText=v=>{const x=String(v??"");return /^[\s]*[=+@-]/.test(x)?"'"+x:x;};
 const lines=[headers,...rows.map(r=>{
  const {value,label}=resultFor(r.code),sector=heat?.item(r.code);
  return [date(day.D),date(day.T||exitBook?.T),date(day.U||exitBook?.U),safeText(r.code),safeText(r.name),safeText(industryFor(r.code)),r.profit_rank,pct(r.profit_score),r.promotion_rank,pct(r.promotion_probability),promotionLabel(observed.get(r.code)),tChange(r.code).label,num(value)?pct(value):"",num(value)?"已核验":exitBook?.byCode.get(r.code)?.status==="PENDING"?"待退出":label,exitBook?date(exitBook.as_of):"",
    ...(isMX?[mx04s,safeText(r.mx04s_role),safeText(r.mx04s_score_source),safeText(r.mx04s_c_rank),safeText(r.sd01_profit_rank),pct(r.sd01_profit_score)]:[]),
    safeText(sector?.name),sector?.score??"",sector?.up??""];
 })];
 const csv=lines.map(fields=>fields.map(v=>'"'+String(v).replaceAll('"','""')+'"').join(",")).join("\r\n");
 const url=URL.createObjectURL(new Blob(["\uFEFF",csv,"\r\n"],{type:"text/csv;charset=utf-8"})),a=el("a");
 a.href=url;const orderName=outcomeSort?measures[outcomeSort.metric]+(outcomeSort.desc?"降序":"升序"):(sort==="profit"?"盈利":"晋级");a.download="DC30-"+day.D+"-"+orderName+"-"+rows.length+"只.csv";
 document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
}
function drawRank(){
 const body=$("rankBody");body.replaceChildren(); const rows=day?.rows||[],lst=visibleRows();
 for(const metric of Object.keys(measures))updateShares(metric,rows);
 $("byPromo").setAttribute("aria-pressed",String(!outcomeSort&&sort==="promotion"));$("byProfit").setAttribute("aria-pressed",String(!outcomeSort&&sort==="profit"));
 const observed=observedResults();
 function badge(tr,n,kind,prefix,value,sign){
  const td=cell(tr);td.className="rankCol";
  const tag=el("span",String(n));tag.className="rankBadge "+kind;
  tag.setAttribute("aria-label",prefix+"第 "+n+" 名");td.append(tag);
  const score=el("span",pct(value,sign));if(sign){direction(score,value);score.classList.add("estimatedProfit");}score.classList.add("phoneMetric");td.append(score);return score;
 }
 for(const r of lst){
  const tr=el("tr"),codeCell=cell(tr),code=el("span",r.code),stock=cell(tr);
  codeCell.className="codeCol";code.className="ticker";codeCell.append(code);
  stock.className="nameCol";
  const inline=el("span",r.code),name=el("span",r.name||"名称未提供");
  inline.className="inlineCode";name.className="stock";
  stock.append(inline," ",name);window.DC30View.markDualTopTen(stock,r.profit_rank,r.promotion_rank);
  if(day.model_version===mx04s&&r.mx04s_role){
   const role=el("span",r.mx04s_role);role.className="mxRole";stock.append(role);
  }
  const industry=cell(tr);industry.className="industryCol industry";
  if(heat){
   industry.append(heat.chip(r.code));
   industry.title="基础行业 · "+industryFor(r.code);
  }else{
   industry.textContent=industryFor(r.code);
   industry.title="基础行业 · 涨停行业热度待核验";
  }
  const mobileScore=badge(tr,r.profit_rank,"profitBadge","盈利",r.profit_score,true);
  const value=cell(tr,pct(r.profit_score,true));direction(value,r.profit_score);value.classList.add("metricCol","estimatedProfit");
  if(day.model_version===window.DC30View.sd01)value.title=mobileScore.title=window.DC30View.sd01Legs(r);
  if(day.model_version===mx04s)value.title=mobileScore.title=mx04sDetail(r);
  badge(tr,r.promotion_rank,"promotionBadge","晋级",r.promotion_probability,false);
  cell(tr,pct(r.promotion_probability)).className="metricCol";
  const obs=observed.get(r.code),result=cell(tr);result.className="resultCol";result.append(truth(promotionLabel(obs),obs==null?"pending":obs?"final":"neutral"));
  const change=tChange(r.code),closeCell=cell(tr,change.label);direction(closeCell,change.value);closeCell.classList.add("tCloseCol");if(num(change.value))closeCell.classList.add("observedChange");
  exitCell(tr,r.code);body.append(tr);
 }
 if(rows.length){
  const basis="全池按 T 日竞价模拟买入，T+1 "+(exitBook?.exit_clock||"时点待核")+" 起模拟退出，已扣 0.45% 往返成本。";
  const t=exitBook?basis+" 到期数据截至 "+date(exitBook.as_of)+"。":exitMode==="missing"?"该日退出数据暂不可核验。":null;
  msg("exitNote",t);
 }else msg("exitNote","");
 const more=rows.length>10;
 visible("toggleAll",more);$("toggleAll").setAttribute("aria-expanded",String(more&&expanded));$("toggleAll").setAttribute("aria-controls","rankBody");
 set("toggleAll",expanded?"收起，仅看前 10":"展开全部（共 "+rows.length+" 只）");$("downloadRows").disabled=!lst.length;
 visible("rankTable",!!lst.length);
 msg("rankEmpty",lst.length?"":day?.status==="EMPTY"?"上游已确认，当日合格首板为 0 只。":day?.status==="DATA_PENDING"?"本交易日上游数据尚未齐备，暂无可核验名单。":day?.status==="BACKTEST"?"该历史回放未列出候选。":"暂无可核验榜单。");
}
function updateDates(curr){
 const t=day?.T||exitBook?.T,u=day?.U||exitBook?.U;
 set("D",date(curr));set("T",date(t));set("U",date(u));
 set("closeDate",datere.test(t)?date(t):"日期待核");set("exitDate",datere.test(u)?date(u):"日期待核");
 set("headDates","D "+date(curr)+" · T "+date(t)+" · T+1 "+date(u));
}
const beijingFormatter=new Intl.DateTimeFormat("en-GB",{timeZone:"Asia/Shanghai",year:"numeric",month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",hourCycle:"h23"});
function beijingMinute(stamp){
 const d=Object.fromEntries(beijingFormatter.formatToParts(stamp).map(p=>[p.type,p.value]));
 return d.year+"-"+d.month+"-"+d.day+" "+d.hour+":"+d.minute;
}
function summaryState(value){document.querySelector(".summary").dataset.state=value;}
function paint(d=null){
 const curr=day?.D||d;updateDates(curr);set("rankDate","D 日 "+date(curr));
 const version=day?.model_version, filled=version===window.DC30View.original057;
 set("rankModel",version?"盈利模型 · "+window.DC30View.modelName(version):"");visible("rankModel",!!version);
 const isSD01=version===window.DC30View.sd01,isMX=version===mx04s;
 $("rankModel").classList.toggle("mx04s",isMX);
 $("rankModel").classList.toggle("sd01",isSD01);
 if((isSD01||isMX)&&day.rows.length){
  const n=day.sd01_minute_count;
  $("rankModel").append(" · D 日分钟覆盖 "+(Number.isInteger(n)&&n>=0&&n<=day.rows.length?n+"/"+day.rows.length:"待核验"));
 }
 const meaning=isMX?mx04sBasis:isSD01?"SD01 按 D 日信息预测 T 买入至收盘、隔夜和次日开盘至 10:19 的收益，合计扣除 0.45% 成本。D 日分钟数据不全时保留缺值。":filled?"盈利分表示模拟买入后预计扣费净收益，训练退出时点为 13:01。":"盈利分表示模型预计的席位净收益。";
 set("profitBasis","完整首板晋级与盈利排序。"+meaning);
 $("profitHeading").replaceChildren(isMX?"参考分 ":"盈利分 ",el("small",isMX?"不含席位分工":"预计净收益"));
 $("profitHeading").title=meaning;
 const roles=day?.rows.length>=3?"盈1 稳健席 · 盈2 综合席 · 盈3 大赢家席。":"不足三只，保留 MX02-C 原序。";
 const preview=isSD01&&curr===latestD&&curr<mx04sStart;
 msg("mxNotes",isMX&&day.rows.length?roles+meaning:preview?"MX04-S 三席分工模型自 D "+date(mx04sStart)+" 起启用，当前显示最近冻结的 SD01 名单。":"");
 const stamp=day?.frozen_at&&new Date(day.frozen_at);
 const showStamp=stamp instanceof Date&&Number.isFinite(stamp.getTime())&&day.status==="READY";
 set("freezeTime",showStamp?"冻结 "+beijingMinute(stamp):"");visible("freezeTime",showStamp);
 summaryState(({READY:"normal",EMPTY:"normal",BACKTEST:"warn",DATA_PENDING:"pending"})[day?.status]||"pending");
 const label={READY:"正式前瞻",BACKTEST:"历史回放",EMPTY:"已确认空池",DATA_PENDING:"上游待齐"}[day?.status]||"未取得数据";
 set("status",label);$("status").className="badge"+(day?.status==="READY"||day?.status==="EMPTY"?"":" warn");
 set("summaryTitle",day?{READY:"晋级榜与盈利排序已生成",EMPTY:"当日无合格首板",DATA_PENDING:"当日数据待核实",BACKTEST:"历史研究回放 · 全首板名单"}[day.status]:"尚未取得当日榜单");
 set("summaryNote",[day?.note||"",day?.status==="BACKTEST"?"回放不计入正式影子账户。":""].filter(Boolean).join(" ")||"每个名次对应当日排序。盈亏按账本实际结算状态显示。");
 $("modelLink").href="./models.html"+(datere.test(curr)?"?d="+curr:"");if($("riskLink"))$("riskLink").href="./risk.html"+(datere.test(curr)?"?d="+curr:"");nav(curr);drawRank();
}
async function loadDay(d,wantLatest){
 heat=null;window.DC30Heat?.reset();
 const id=++requestId;expanded=false;outcomeSort=null;day=null;industries=new Map();tCloses=null;exitBook=null;exitMode="loading";paint(d);set("summaryTitle","正在读取榜单");msg("rankEmpty","正在读取榜单…");
 if(d&&!datere.test(d)){summaryState("failure");set("summaryTitle","无效的历史日期");msg("rankEmpty","请选择历史日期或刷新最新名单。");return;}
 try{const out=await read(wantLatest||!d?"latest.json":"days/"+d+".json");if(id!==requestId)return;const x=validDay(out.data,d||null);day=x;if(wantLatest||!d)latestD=x.D;paint(d);void loadExits(x,id);void loadIndustries(x,id);void loadTCloses(x,id);}
 catch(e){if(id!==requestId)return;day=null;paint(d);summaryState("failure");set("summaryTitle","榜单读取或校验失败");msg("rankEmpty",(e.message||"读取失败")+"。请稍后刷新，当前未显示其他日期的名单。");}
}
async function loadSupplement(){
 const [h,s]=await Promise.allSettled(["history.json","promotion.json"].map(read));
 if(h.status==="fulfilled"&&Array.isArray(h.value.data.dates)){dates=[...new Set(h.value.data.dates.filter(d=>typeof d==="string"&&datere.test(d)))].sort();nav(day?.D||new URL(location).searchParams.get("d"));}
 else{dates=[];nav(day?.D);msg("transport","历史索引暂不可用，请核对当前显示的榜单日期。");}
 stats=s.status==="fulfilled"?s.value.data:null;if(day)drawRank();
}
$("datePicker").onchange=e=>navigate(e.target.value);$("refresh").onclick=()=>{dates=[];latestD=null;msg("transport","");navigate("",true);loadSupplement();};
for(const metric of Object.keys(measures)){
 const box=$(metric+"Shares");
 box.querySelector(".up").onclick=()=>sortByOutcome(metric,true);
 box.querySelector(".down").onclick=()=>sortByOutcome(metric,false);
}
function selectSort(next){if(outcomeSort||sort!==next)expanded=false;outcomeSort=null;sort=next;drawRank();}
$("byPromo").onclick=()=>selectSort("promotion");$("byProfit").onclick=()=>selectSort("profit");
$("toggleAll").onclick=()=>{expanded=!expanded;if(!expanded)outcomeSort=null;drawRank();};$("downloadRows").onclick=downloadRows;
function highlight(){
 const hash=location.hash||"#rankings";
 document.querySelectorAll(".workspace a").forEach(a=>{const active=a.pathname===location.pathname&&a.hash===hash;a.classList.toggle("active",active);if(active)a.setAttribute("aria-current","location");else a.removeAttribute("aria-current");});
}
addEventListener("hashchange",()=>{if(!legacy())highlight();});
addEventListener("popstate",()=>{if(legacy())return;const d=new URL(location).searchParams.get("d")||"";loadDay(d,!d);highlight();});
highlight();const d=new URL(location).searchParams.get("d")||"";loadDay(d,!d);loadSupplement();
})();
