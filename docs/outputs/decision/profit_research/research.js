"use strict";
(()=>{
const $=id=>document.getElementById(id),mk=(tag,t,cls)=>{const n=document.createElement(tag);if(t!==undefined)n.textContent=t;if(cls)n.className=cls;return n;};
const {markDualTopTen,mx04s,mx04sFacts,mx04sDetail,mx04sManifest,mx04sBasis,sd01,sd01Facts,sd01Legs,sd01Manifest,original057,rank4,modelName}=window.DC30View;
const add=(host,...kids)=>host.append(...kids),txt=(id,t)=>$(id).textContent=t;
const opt=(select,entries,empty)=>{let previous=select.value;select.replaceChildren(new Option(empty,""),...entries.map(([v,t])=>new Option(t,String(v))));if([...select.options].some(x=>x.value===previous))select.value=previous;};
const root=new URL("../../../data/",document.baseURI),finite=Number.isFinite;
const dateRx=/^\d{8}$/,date=x=>dateRx.test(x||"")?x.slice(0,4)+"-"+x.slice(4,6)+"-"+x.slice(6):"待核验";
const nums=a=>a.filter(isSettled).map(r=>r.net_return),avg=a=>a.length?a.reduce((s,v)=>s+v,0)/a.length:null;
const percent=(x,sign=true)=>finite(x)?(x>0&&sign?"+":"")+(x*100).toFixed(2)+"%":"—",direction=x=>finite(x)?x>0?"up":x<0?"down":"":"";
const nameOf={SETTLED:"已结算",PENDING:"未到期",NO_FILL:"未成交",DEFERRED:"到期受限",ENTRY_UNKNOWN:"买入待核",EXIT_UNKNOWN:"退出待核",CALENDAR_PENDING:"日期待核",UNKNOWN:"待核验"};
const reasons={MINUTE_GAP:"缺少退出分钟行情",OPEN_LIMIT_UP:"开盘涨停",T_OPEN_LIMIT_UP:"开盘涨停",NO_CANDIDATE:"当日无该名次"};
const statusLabel=k=>nameOf[k]||"待核验", isSettled=r=>r.status==="SETTLED"&&finite(r.net_return);
const dateKey=v=>v.replaceAll("-",""), infoDate=(id)=>dateKey($(id).value),stateWord=()=>selectedControl()?controlName():scope==="READY"?"正式前瞻":"历史回放";
const repo="https://github.com/njedu2023-prog/DC30",artifact=repo+"/blob/main/cascade/artifacts/frozen-model.json";
function link(title,url){const a=mk("a",title);a.href=url;return a;}
function links(...a){const n=mk("div",undefined,"linkBar");n.append(...a);return n;}
let dataset=null,days=[],missing=[],scope="READY",pg=1,curDays=[],allRows=[],visibleRows=[],ranks=[],pair=null;
let coverageIndex=null,coverageFailed=false,fieldContract=null;
const pageSize=30;
function normalizeDay(d){
 if(!d||!dateRx.test(d.D)||!Array.isArray(d.rows)||typeof d.status!=="string")throw Error("榜单日期或记录不完整");
 const seen=new Set(),pr=new Set(),jr=new Set();for(const r of d.rows){
  if(!r||typeof r.code!=="string"||!r.code||seen.has(r.code)||!Number.isInteger(r.profit_rank)||r.profit_rank<1||r.profit_rank>d.rows.length||pr.has(r.profit_rank)||!Number.isInteger(r.promotion_rank)||r.promotion_rank<1||r.promotion_rank>d.rows.length||jr.has(r.promotion_rank))throw Error("股票或名次不完整");
  seen.add(r.code);pr.add(r.profit_rank);jr.add(r.promotion_rank);
 }return d;
}
const publicSite=location.hostname==="njedu2023-prog.github.io"&&location.pathname.startsWith("/DC30/"),rawRoot="https://raw.githubusercontent.com/njedu2023-prog/DC30/main/docs/data/";
let fallbackUsed=false,unverifiedDigest=false;
const archivedMonths=new Map();
function dataURL(path,base){
 const url=new URL(path,base);
 if(publicSite&&["profit-research.json","forward-training/index.json","exit-study/index.json","model-profile.json"].includes(path))url.searchParams.set("v",Math.floor(Date.now()/60000));
 return url;
}
async function download(url){const r=await fetch(url,{cache:"no-store",signal:AbortSignal.timeout(15000)});if(!r.ok)throw Error("读取失败");return r.arrayBuffer();}
async function read(path,expected,stripFinalLF=false){
 let bytes;
 if(publicSite){try{bytes=await download(dataURL(path,rawRoot));}catch{fallbackUsed=true;}}
 if(!bytes)bytes=await download(dataURL(path,root));
 if(expected!=null){
  if(typeof expected!=="string"||!/^([0-9a-f]{64})$/i.test(expected))throw Error("归档指纹无效");
  if(globalThis.crypto?.subtle){const dig=new Uint8Array(await crypto.subtle.digest("SHA-256",stripFinalLF&&new Uint8Array(bytes).at(-1)===10?bytes.slice(0,-1):bytes)),hex=Array.from(dig,n=>n.toString(16).padStart(2,"0")).join("");if(hex.toLowerCase()!==expected.toLowerCase())throw Error("归档指纹不一致");}
  else unverifiedDigest=true;
 }
 return JSON.parse(new TextDecoder().decode(bytes));
}
async function trainingCoverage(){
 try{
  const report=await read("forward-training/index.json");
  if(report.schema!=="dc30.forward.index.v1"||!Array.isArray(report.days))throw Error();
  if(!dateRx.test(report.as_of)||new Set(report.days.map(d=>d.D)).size!==report.days.length)throw Error();
  if(coverageIndex?.as_of>report.as_of)return;
  if(coverageIndex&&!coverageFailed&&JSON.stringify(coverageIndex)===JSON.stringify(report))return;
  const ds=report.days, sum=k=>ds.reduce((a,d)=>a+d[k],0);
  const frag=document.createDocumentFragment();
  for(const d of ds.slice().reverse()){
   if(!dateRx.test(d.D)||!["at_freeze","pinned_reconstruction","missing"].includes(d.origin)||
      !Array.isArray(d.revisions)||!d.revisions.length)throw Error();
   if(!["n","feature_rows","auction_observed","promoted_known","settled","no_fill","unknown_profit"].every(k=>Number.isInteger(d[k])&&d[k]>=0&&d[k]<=d.n)||d.n!==d.settled+d.no_fill+d.unknown_profit)throw Error();
   const rev=d.revisions.at(-1).path;
   if(!new RegExp("^labels/"+d.D+"-[0-9a-f]{20}\\.json$").test(rev)||
      (d.feature_path!==null&&d.feature_path!=="features/"+d.D+".json"))throw Error();
   const tr=mk("tr"), text=({at_freeze:"出榜时冻结",pinned_reconstruction:"原版本重建",missing:"特征缺失"})[d.origin];
   for(const v of [date(d.D),text,d.feature_rows+" / "+d.n,d.auction_observed,d.promoted_known,d.settled,d.no_fill,d.unknown_profit])tr.append(mk("td",String(v)));
   const td=mk("td");if(d.feature_path)td.append(link("D 特征",new URL("forward-training/"+d.feature_path,root))," · ");
   td.append(link("结果",new URL("forward-training/"+rev,root)));tr.append(td);frag.append(tr);
  }
  coverageIndex=report;coverageFailed=false;drawLab();drawQuantFields();
  $("trainingDays").replaceChildren(frag);
  const latest=ds.filter(d=>d.feature_rows).at(-1);
  if(latest){
   const missing=Object.entries(latest.input_known).filter(([,n])=>n<latest.n);
   txt("trainingMissing","最近一期基础输入覆盖（"+date(latest.D)+"） · "+(missing.length?missing.map(([k,n])=>(fieldNames[k]||k)+" "+n+"/"+latest.n).join("，"):"登记的基础输入均有观测"));
  }
  txt("trainingOverview","截至 "+date(report.as_of)+" · "+ds.length+" 个正式信号日 · 全池 "+sum("n")+" 条 · 出榜时采集 "+ds.filter(d=>d.origin==="at_freeze").reduce((n,d)=>n+d.feature_rows,0)+" 条 · 按原版本重建 "+ds.filter(d=>d.origin==="pinned_reconstruction").reduce((n,d)=>n+d.feature_rows,0)+" 条 · 已核验晋级结果 "+sum("promoted_known")+" 条 · 计划退出日原始标签已结算 "+sum("settled")+" 条。");
 }catch{coverageFailed=true;drawLab();if(!coverageIndex)txt("trainingOverview","采集索引暂不可核验。");}
}
async function init(){
 try{
 const base=await read("profit-research.json");if(base?.schema!=="dc30.profit-research.v1"||!Array.isArray(base.days)||!base.model||base.archives!=null&&!Array.isArray(base.archives))throw Error("研究数据格式不符");
 const firstLoad=!dataset;
 if(dataset?.as_of>base.as_of)return;
 if(dataset&&!missing.length&&$("loadState").hidden&&JSON.stringify(base)===JSON.stringify(dataset))return;
 const missingMonths=[],indexed=new Map(),ingest=(entries)=>{const checked=entries.map(normalizeDay),seen=new Set();for(const d of checked){if(indexed.has(d.D)||seen.has(d.D))throw Error("存在重复的信号日");seen.add(d.D);}for(const d of checked)indexed.set(d.D,d);};ingest(base.days);
 const slices=base.archives||[];let cursor=0;
 async function loadArchives(){while(cursor<slices.length){const file=slices[cursor++];try{
  if(!/^\d{6}$/.test(file?.month)||file.path!=="profit-research/"+file.month+".json")throw Error("归档路径不符");
  const a=archivedMonths.get(file.sha256)||await read(file.path,file.sha256);if(a?.schema!=="dc30.profit-research.month.v1"||a.month!==file.month||!Array.isArray(a.days)||a.days.some(d=>!d?.D?.startsWith(a.month))||Number.isInteger(file.day_count)&&a.days.length!==file.day_count||Number.isInteger(file.row_count)&&a.days.reduce((t,d)=>t+d.rows.length,0)!==file.row_count)throw Error("归档与索引不符");
  ingest(a.days);if(!unverifiedDigest)archivedMonths.set(file.sha256,a);
 }catch{missingMonths.push(/^\d{6}$/.test(file?.month)?file.month:"月份不明");}}}
 await Promise.all(Array.from({length:Math.min(4,slices.length)},loadArchives));missing=missingMonths;dataset=base;days=[...indexed.values()].sort((a,b)=>b.D.localeCompare(a.D));
 const start=days.filter(d=>d.status==="READY").at(-1)?.D;txt("asOf",(start?"正式名单自 "+date(start)+" 起 · ":"")+"数据截至 "+date(base.as_of));$("asOf").parentElement.classList.add("loaded");
 const notices=[];await preparePairs(base,indexed,notices);if(fallbackUsed)notices.push("最新仓库数据读取失败，已回退到本站静态快照。请核对数据日期。");
 if(missing.length)notices.push("部分月度归档未能核验（"+[...new Set(missing)].sort().join("、")+"），统计与导出仅涵盖已读取的日期。");
 if(unverifiedDigest)notices.push("此浏览器无法校验归档 SHA-256 指纹。");
 $("loadState").hidden=!notices.length;txt("loadState",notices.join(" "));
 $("exportJson").disabled=false;const release=base.model.official_profit_release;
 const deployed=deployedModel(base);
 if(firstLoad&&requestedScope==="replay")scope="BACKTEST";
 versionOptions();
 if(firstLoad){
  const initial=scope==="BACKTEST"?(replay.length?mx04s:""):[deployed?.id,release?.id].find(v=>v&&days.some(d=>d.status==="READY"&&d.model_version===v));
  if(initial)$("version").value=initial;
 }
 modelView();draw(!firstLoad);
 }catch(e){$("loadState").hidden=false;txt("loadState",(dataset?"本次更新失败，当前数据截至 "+date(dataset.as_of)+"。":"研究数据暂不可用。")+(e.message||"请稍后刷新")+"。");}
}
const deployedModel=({model})=>model.deployed_profit_release||model.mx04s_release||model.sd01_release||model.official_profit_release;
const dual=window.DC30Pair, control="SD01@MX04-S";
let replay=[],forwardPair=[],reference={READY:[],BACKTEST:[]},pairedReport=null,pairSize=3;
const selectedControl=()=>$("version").value===control;
const shownModel=()=>selectedControl()?sd01:$("version").value;
const controlName=()=>scope==="BACKTEST"?"SD01 同期原榜":"SD01 同期前瞻对照";
const originLabel={replay:"事后回放",prospective:"竞价前对照",historical_control:"同期原榜"};
const requestedScope=new URLSearchParams(location.search).get("scope");
async function preparePairs(base,indexed,notices){
 replay=[];forwardPair=[];reference={READY:[],BACKTEST:[]};
 const file=base.mx04s_replay;
 if(file)try{
  if(file.path!=="mx04s-replay.json"||!/^[a-f0-9]{64}$/.test(file.sha256))throw Error();
  const raw=archivedMonths.get(file.sha256)||await read(file.path,file.sha256);
  const back=dual.replayDays(raw,base.model,indexed);
  reference.BACKTEST=dual.comparisonDays(back);replay=back;
  if(!unverifiedDigest)archivedMonths.set(file.sha256,raw);
 }catch{notices.push("MX04-S 回放名册或原榜暂未核验，历史对照暂不可用。");}
 try{
  const live=dual.forwardDays(days);
  reference.READY=dual.comparisonDays(live);forwardPair=live;
 }catch{notices.push("SD01 同期名次不完整，前瞻对照暂不可用。");}
}
function versionOptions(){
 const deployed=deployedModel(dataset);
 const listed=scope==="READY"?[deployed?.id,dataset.model.official_profit_release?.id,...days.map(d=>d.model_version)]:
   [...replay,...days.filter(d=>d.status==="BACKTEST")].map(d=>d.model_version);
 const options=[...new Set(listed.filter(Boolean))].map(v=>[v,modelName(v)+(v===deployed?.id?(scope==="READY"?"（当前出榜模型）":"（事后回放）"):"")]);
 if(reference[scope].length)options.splice(1,0,[control,controlName()]);
 opt($("version"),options,scope==="READY"?"全部正式版本":"全部回放版本");
 for(const option of $("version").options)option.classList.toggle("current-version",option.value===deployed?.id);
}
function inScope(){
 if(selectedControl())return reference[scope];
 const version=$("version").value;
 const list=days.filter(d=>d.status===scope&&(!version||d.model_version===version));
 if(scope==="BACKTEST"&&(!version||version===mx04s))return [...list,...replay].sort((a,b)=>b.D.localeCompare(a.D));
 return list;
}
function switchScope(next){
 if(scope===next)return;
 scope=next;clear();versionOptions();
 const url=new URL(location.href);
 if(next==="BACKTEST")url.searchParams.set("scope","replay");else url.searchParams.delete("scope");
 history.replaceState(null,"",url);
 if((scope==="BACKTEST"&&replay.length)||(scope==="READY"&&forwardPair.length))$("version").value=mx04s;
 draw();
}
function drawPair(){
 const selected=new Set(curDays.map(d=>d.D));
 const matches=(scope==="READY"?forwardPair:replay).filter(d=>selected.has(d.D));
 const host=$("dualCompare");
 host.hidden=!matches.length;pairedReport=null;
 if(!matches.length)return;
 const s=dual.stats(matches,pairSize,stakeCny);
 pairedReport={...s,scope,mx04s_origin:scope==="READY"?"official":"replay",sd01_origin:scope==="READY"?"prospective":"official"};
 for(const button of $("dualSizes").children)button.setAttribute("aria-pressed",String(+button.dataset.size===pairSize));
 const title={1:"第一名",3:"前三",10:"前十"}[pairSize];
 txt("dualKind",(scope==="READY"?"竞价前冻结":"历史回放")+" · "+title);
 for(const [id,v] of [["dualMx",s.mx04s.pnl_cny],["dualSd",s.sd01.pnl_cny],["dualDelta",s.difference_cny]]){
  txt(id,money(v));$(id).className=direction(v);
 }
 txt("dualCount",s.matched+" / "+s.days+" 期");
 const rows=$("dualRows");rows.replaceChildren();
 for(const d of s.daily){
  const tr=mk("tr");
  add(tr,mk("td",date(d.D)),...[d.mx04s.pnl_cny,d.sd01.pnl_cny,d.difference_cny].map(v=>mk("td",money(v),direction(v))),
      mk("td",d.complete?"已纳入":"待结 "+d.mx04s.pending+" / "+d.sd01.pending+" 席"));
  rows.append(tr);
 }
}
for(const button of $("dualSizes").children)button.onclick=()=>{pairSize=+button.dataset.size;drawPair();};
$("openReplay").onclick=()=>switchScope("BACKTEST");
function periodOptions(){const scoped=inScope(),uniq=a=>[...new Set(a)].sort().reverse();
 opt($("year"),uniq(scoped.map(d=>d.D.slice(0,4))).map(v=>[v,v]),"全部年份");
 const y=$("year").value;opt($("month"),uniq(scoped.filter(d=>!y||d.D.startsWith(y)).map(d=>d.D.slice(0,6))).map(v=>[v,v.slice(0,4)+"-"+v.slice(4)]),"全部月份");}
function draw(keepPage=false){if(!dataset)return;periodOptions();const a=infoDate("from"),b=infoDate("to"),y=$("year").value,m=$("month").value;
 curDays=inScope().filter(d=>(!y||d.D.startsWith(y))&&(!m||d.D.startsWith(m))&&(!a||d.D>=a)&&(!b||d.D<=b));
 allRows=curDays.flatMap(d=>d.rows.map(row=>({...row,D:d.D,T:d.T,U:d.U,kind:d.status,model_version:d.model_version,official_version:d.official_version,ranking_origin:d.ranking_origin,final_exit_path:d.final_exit_path}))).sort((a,b)=>b.D.localeCompare(a.D)||a.profit_rank-b.profit_rank);
 $("forward").setAttribute("aria-pressed",String(scope==="READY"));$("replay").setAttribute("aria-pressed",String(scope==="BACKTEST"));
 const deployed=deployedModel(dataset);
 txt("modelStart",scope==="READY"&&deployed&&($("version").value===deployed.id||selectedControl())?"· "+date(deployed.effective_from)+" 起":"");
 const waiting=deployed?.id===mx04s&&!days.some(d=>d.status==="READY"&&d.model_version===mx04s);
 const hasMX=curDays.some(d=>d.model_version===mx04s);
 let note="仅统计正式冻结榜单。";
 if(scope==="BACKTEST")note=selectedControl()?"SD01 为同期实际冻结的原榜，用于核对 MX04-S 历史回放。":
   hasMX?"MX04-S 使用当日归档事后复算，与同期 SD01 原榜共用退出结果。回放不计入正式前瞻。":"按历史榜单回放，表现单独计算。";
 else if(selectedControl())note="仅统计 MX04-S 启用后与其同时冻结的 SD01 全池对照。";
 txt("scopeLabel",stateWord());txt("scopeNote",a&&b&&a>b?"起始日期晚于截至日期，请调整区间。":note+" 当前范围 "+curDays.length+" 个信号日。");
 if(waiting&&scope==="READY")$("scopeNote").append(" MX04-S 自 D "+date(deployed.effective_from)+" 起启用，首份正式名单尚未冻结。");
 $("openReplay").hidden=scope!=="READY"||!replay.length;
 txt("openReplay","查看 MX04-S 历史回放（"+replay.length+" 期） →");
 txt("evidenceScore",hasMX?(curDays.every(d=>d.model_version===mx04s)?"参考分":"盈利分 / 参考分"):"盈利分");
 $("evidenceBasis").hidden=!hasMX;
 txt("evidenceBasis","MX04-S · "+mx04sBasis);
 drawLab();drawExitStudy();
 const coverage=$("dayCoverage");coverage.replaceChildren();const cal=mk("div",undefined,"days");
 for(const d of curDays){const n=d.rows.filter(isSettled).length,button=mk("button",date(d.D));button.type="button";button.append(mk("small",d.rows.length+" 只 · 已结算 "+n));button.onclick=()=>{$("evidenceDay").value=d.D;pg=1;drawEvidence();location.hash="evidence";};cal.append(button);}if(!curDays.length)cal.append("当前区间没有该类记录。");coverage.append(cal);
 opt($("evidenceDay"),curDays.map(d=>[d.D,date(d.D)]),"全部信号日");
 rankingTable();drawPair();drawComparison();
 const statuses=[...new Set(allRows.map(r=>r.status||"UNKNOWN"))].sort(),ns=[...new Set(allRows.map(r=>r.profit_rank))].sort((a,b)=>a-b);
 opt($("rowStatus"),statuses.map(k=>[k,statusLabel(k)]),"全部状态");opt($("rankFilter"),ns.map(n=>[n,"盈"+n]),"全部名次");if(keepPage!==true)pg=1;drawEvidence();
}
async function loadFieldContract(){try{
 const data=await read("forward-training/contract-v1.json");
 if(data.version!=="dc30.quant-panel.v1"||data.source!=="njedu2023-prog/a-share-top3-data"||!data.fields)throw Error();
 fieldContract=data;drawQuantFields();
 }catch{txt("quantFields","字段字典暂不可核验。");}}
function drawQuantFields(){
 if(!fieldContract)return;
 const host=$("quantFields");host.replaceChildren();
 const groups=new Map();for(const [key,spec] of Object.entries(fieldContract.fields)){
 if(!groups.has(spec.group))groups.set(spec.group,[]);groups.get(spec.group).push([key,spec]);}
 const ds=coverageIndex?.days||[],latest=ds.filter(d=>d.quant_coverage&&d.quant_contract===fieldContract.version).at(-1);
 host.append(mk("p",Object.keys(fieldContract.fields).length+" 个 D 日候选字段 · "+groups.size+" 组 · "+(latest?date(latest.D)+" 全池覆盖（有值 / 应有字段值）":"尚无可核验覆盖")+"。新字段随以后出榜采集。","caption"));
 for(const [name,items] of groups){const d=mk("details"),c=latest?.quant_coverage?.[name];d.append(mk("summary",name+" · "+items.length+" 项 · "+(c?c.observed+" / "+c.possible:"—")));const dl=mk("dl",undefined,"infoList");
 for(const [k,spec] of items)add(dl,mk("dt",k),mk("dd",spec.unit+" · "+spec.source));d.append(dl);host.append(d);}
}
function topTenCleared(day){
 const seats=day.rows.filter(r=>r.profit_rank<=10);
 return seats.length>0&&seats.every(r=>isSettled(r)||r.status==="NO_FILL");
}
function drawLab(){
 const idx=coverageIndex,ds=idx?.days, total=(arr,k)=>arr.reduce((s,d)=>s+d[k],0);
 const wait=coverageFailed?"采集索引暂不可核验":"等待读取采集索引";
 if(ds){
  const final=dataset?.final_coverage;
  const verified=dataset?.as_of===idx.as_of&&ds.every(d=>{
   const v=final?.[d.D];return v&&v.n===d.n&&[v.settled,v.no_fill,v.unknown_profit].every(n=>Number.isInteger(n)&&n>=0)&&v.settled+v.no_fill+v.unknown_profit===v.n;
  });
  const eligible=verified?ds.filter(d=>d.n>0&&final[d.D].unknown_profit===0):[];
  const matureDays=eligible.filter(d=>d.feature_rows===d.n&&d.promoted_known===d.n);
  const mature=matureDays.length,bars=$("progress");bars.replaceChildren();
  for(const limit of [60,120,250]){
   const el=mk("div"),pr=mk("progress");pr.max=limit;pr.setAttribute("aria-label",limit+" 日积累进度");
   if(verified){pr.value=Math.min(mature,limit);pr.title=(100*mature/limit).toFixed(1)+"%";}
   add(el,mk("strong",verified?mature:"—"),mk("small"," / "+limit+" 日"),pr);bars.append(el);
  }
  const promoDays=ds.filter(d=>d.n>0&&d.promoted_known===d.n).length;
  const rosters=new Map(days.filter(d=>d.forward).map(d=>[d.D,d]));
  const haveLists=verified&&ds.every(d=>rosters.get(d.D)?.rows.length===d.n);
  const topCount=haveLists?ds.filter(d=>topTenCleared(rosters.get(d.D))).length:"待核";
  txt("readyNote",verified?"截至 "+date(idx.as_of)+"，盈利前十已结清 "+topCount+" 期，全池最终席位结果齐全 "+eligible.length+" 期。全池晋级结果齐全 "+promoDays+" 期，具备全池特征和两项结果的训练成熟日 "+mature+" 天。"+(mature?"最近成熟的信号日为 "+matureDays.map(d=>d.D).sort().slice(-5).map(date).join("、")+"。":"")+(coverageFailed?"最新采集索引读取失败，显示上次核验结果。":""):"正在核对同一数据日期的采集索引与最终退出证据。");
  const origin=k=>total(ds.filter(d=>d.origin===k),"feature_rows");
  txt("origins","出榜时采集 "+origin("at_freeze")+" 条 · 按原版本重建 "+origin("pinned_reconstruction")+" 条 · 特征档案缺失 "+(total(ds,"n")-total(ds,"feature_rows"))+" 条。");
  const latest=ds.filter(d=>d.feature_rows>0).at(-1);const fields=Object.entries(latest?.input_known||{});
  txt("inputCoverage",latest?"最近一期 D "+date(latest.D)+" · 全池均有观测的原始输入 "+fields.filter(([,n])=>n===latest.n).length+" / "+fields.length+" 项。":"尚无特征记录。");
 }else{txt("progress",wait);txt("origins",wait);txt("readyNote","");txt("inputCoverage",wait);}
 if(!dataset)return;
 const lookup=new Map((ds||[]).map(d=>[d.D,d])),selected=curDays.map(d=>lookup.get(d.D)).filter((d,i)=>d&&d.n===curDays[i].rows.length);
 const has=scope==="READY"&&ds&&idx.as_of===dataset.as_of&&selected.length===curDays.length;
 const settled=allRows.filter(isSettled).length,noFill=allRows.filter(r=>r.status==="NO_FILL").length;
 const measures=[["所选交易日",curDays.length],["全池候选记录",allRows.length],["独立股票",new Set(allRows.map(r=>r.code)).size],["已归档特征记录",has?total(selected,"feature_rows"):"—"],["已核验席位结果",settled+noFill]];
 const metrics=$("metrics");metrics.replaceChildren();
 for(const [l,v] of measures){const x=mk("div",undefined,"metric");add(x,mk("small",l),mk("b",v));metrics.append(x);}
 const quality=$("quality"),chips=mk("div",undefined,"chips");quality.replaceChildren(chips);
 const outstanding=allRows.filter(r=>!isSettled(r)&&r.status!=="NO_FILL");
 const upcoming=outstanding.filter(r=>dateRx.test(r.U)&&r.U>dataset.as_of).length;
 const deferred=outstanding.filter(r=>r.status==="DEFERRED"&&dateRx.test(r.U)&&r.U<=dataset.as_of).length;
 for(const [l,v,c] of [["等待退出日",upcoming,""],["到期受限待退出",deferred,"warn"],["其他到期或日期待核",outstanding.length-upcoming-deferred,"warn"],["确认未成交",noFill,""]])chips.append(mk("span",l+" "+v,"pill "+c));
 const tiles=mk("div",undefined,"tiles");
 for(const [l,v] of [["T 竞价有行情",has?total(selected,"auction_observed"):"—"],["T 晋级已核验",has?total(selected,"promoted_known"):"—"],["扣费成交已结算",settled]]){const t=mk("div");add(t,mk("small",l),mk("b",v));tiles.append(t);}
 quality.append(tiles,mk("p","核验截至 "+date(dataset.as_of)+"。"+(has?"特征记录含出榜时采集和原版本重建。竞价行情用于模拟成交核验，已核验席位结果含确认未成交的现金席位。":scope==="BACKTEST"?"历史回放单独统计。前瞻采集指标仅对正式名单展示。":"所选区间与前瞻索引尚未完整匹配，未核实项显示为 —。"),"caption"));
}
// Fixed notional per trade, matching the model comparison. Round only after summing.
const stakeCny=100000;
const moneyFormat=new Intl.NumberFormat("zh-CN",{minimumFractionDigits:2,maximumFractionDigits:2,signDisplay:"exceptZero"});
const money=x=>finite(x)?moneyFormat.format(x):"—";
let rankSummary=null;
function rankStats(rows){
 const returns=nums(rows),settled=returns.length;
 const wins=returns.filter(x=>x>0).length,noFill=rows.filter(r=>r.status==="NO_FILL").length;
 const sum=returns.reduce((total,r)=>total+r,0);
 returns.sort((x,y)=>x-y);
 return {
  candidates:rows.length,settled,wins,no_fill:noFill,pending:rows.length-settled-noFill,
  realized_equal_budget_cny:settled?Number((sum*stakeCny).toFixed(2)):null,
  win_rate:settled?wins/settled:null,mean:settled?sum/settled:null,
  median:settled?(returns[Math.floor((settled-1)/2)]+returns[Math.floor(settled/2)])/2:null,
  worst:returns[0]??null
 };
}
function showRankEvidence(rank){
 for(const id of ["query","rowStatus","evidenceDay"])$(id).value="";
 $("rankFilter").value=String(rank);
 pg=1;drawEvidence();location.hash="evidence";
 $("rankFilter").focus({preventScroll:true});
}
function rankingTable(){
 const top=allRows.filter(r=>r.profit_rank<=10);
 ranks=Array.from({length:10},(_,i)=>({rank:i+1,...rankStats(top.filter(r=>r.profit_rank===i+1))}));
 rankSummary={stake_cny:stakeCny,...rankStats(top)};
 const s=rankSummary;
 const metric=(id,value,cls="")=>{txt(id,value);$(id).className=cls;};
 txt("rankRange",stateWord()+" · "+(curDays.length?date(curDays.at(-1).D)+" 至 "+date(curDays[0].D):"暂无记录"));
 metric("rankTotal",money(s.realized_equal_budget_cny),direction(s.realized_equal_budget_cny));
 txt("rankPrincipal",s.settled?"已结算投入 "+(s.settled*stakeCny/10000).toLocaleString("zh-CN")+" 万元":"暂无已结算成交");
 txt("rankClosed",s.settled+" / "+s.candidates);
 txt("rankPending","未买 "+s.no_fill+" · 待结 "+s.pending);
 txt("rankWin",percent(s.win_rate,false));
 txt("rankWins",s.wins+" 笔盈利 / "+s.settled+" 笔已退出");
 metric("rankMean",percent(s.mean),direction(s.mean));
 txt("rankMeanMoney",s.settled?"每注平均 "+money(s.mean*stakeCny)+" 元":"等待退出结果");
 const max=Math.max(...ranks.map(r=>Math.abs(r.realized_equal_budget_cny??0)));
 const tb=$("rankBody");tb.replaceChildren();
 for(const r of ranks){
  const amount=r.realized_equal_budget_cny;
  const tr=mk("tr"),head=mk("th"),btn=mk("button","盈"+r.rank,"rankLink");
  head.scope="row";btn.type="button";btn.disabled=!r.candidates;
  btn.setAttribute("aria-label","查看盈"+r.rank+"逐股证据");
  btn.onclick=()=>showRankEvidence(r.rank);head.append(btn);
  const cell=mk("td",undefined,"pnlCell "+direction(amount));
  const wrap=mk("div",undefined,"pnlValue"),scale=mk("span",undefined,"pnlScale");
  scale.setAttribute("aria-hidden","true");
  if(amount){
   const bar=mk("i");bar.style.width=(50*Math.abs(amount)/max)+"%";scale.append(bar);
  }
  add(wrap,scale,mk("b",money(amount)));cell.append(wrap);
  add(tr,head,cell,mk("td",r.candidates),mk("td",r.settled),mk("td",percent(r.win_rate,false)),
      ...["mean","median","worst"].map(k=>mk("td",percent(r[k]),direction(r[k]))),
      mk("td",r.no_fill),mk("td",r.pending));
  tb.append(tr);
 }
}
function drawComparison(){
 const p=[],coverage=[];
 for(const d of curDays){
  const settled=d.rows.filter(isSettled).length,noFill=d.rows.filter(r=>r.status==="NO_FILL").length;
  const unknown=d.rows.length-settled-noFill,deferred=d.rows.filter(r=>r.status==="DEFERRED").length;
  const complete=d.rows.length>0&&unknown===0;
  coverage.push({D:d.D,U:d.U,settled,no_fill:noFill,unknown,deferred,complete,top_complete:topTenCleared(d)});
  if(complete){const net=r=>isSettled(r)?r.net_return:0;p.push([avg(d.rows.filter(r=>r.profit_rank<=10).map(net)),avg(d.rows.map(net))]);}
 }
 const topDays=coverage.filter(d=>d.top_complete).length;
 const top=avg(p.map(x=>x[0])),pool=avg(p.map(x=>x[1]));pair={top_complete_days:topDays,basis:"complete_daily_seats_net_of_cost",days:p.length,top10:top,full_pool:pool,difference:p.length?top-pool:null,coverage};
 const box=$("sortingValue");box.replaceChildren(mk("h3","同日等权对照 · 盈利前十能否跑赢全池？"));const vals=mk("div",undefined,"aggregate");
 for(const [lbl,value,v] of [["盈利前十已结清",topDays+" 期",null],["全池结果完整",p.length+" 天",null],["可比日盈利前十",percent(top),top],["同日全池",percent(pool),pool],["超额",percent(pair.difference),pair.difference]]){const item=mk("span",lbl);item.append(mk("b",value,direction(v)));vals.append(item);}
 add(box,vals,mk("p","仅纳入全池席位结果齐全的 D 日。确认未成交按 0，缺证据的日期等待补齐。先在日内等权，再对日期等权。当日不足十只时使用实际名次。","muted"));
 const included=coverage.filter(d=>d.complete).map(d=>d.D).sort();
 if(included.length)box.append(mk("p",(included.length>5?"最近纳入的 D 日":"纳入的 D 日")+" "+included.slice(-5).map(date).join("、")+"。核验截至 "+date(dataset.as_of)+"。","caption"));
 const gapDays=coverage.filter(d=>d.top_complete&&!d.complete);
 if(gapDays.length){
  const gapDay=gapDays.reduce((a,b)=>a.D>b.D?a:b),list=curDays.find(d=>d.D===gapDay.D);
  const pending=list.rows.filter(r=>!isSettled(r)&&r.status!=="NO_FILL");
  const examples=pending.slice(0,3).map(r=>r.name+"（盈"+r.profit_rank+"，"+statusLabel(r.status)+"）").join("、");
  box.append(mk("p",date(list.D)+" 的前十已结清，全池还有 "+pending.length+" 只待确认最终结果，包括"+examples+"。","caption"));
 }
 const daily=mk("details",undefined,"strip");daily.append(mk("summary","逐日纳入与等待原因"));
 for(const d of coverage){
  const reason=d.complete?"已纳入":!d.unknown?"空池":dateRx.test(d.U)&&d.U>dataset.as_of?"等待退出日 "+date(d.U):[d.deferred?"到期受限 "+d.deferred+" 只":"",d.unknown>d.deferred?"待核验 "+(d.unknown-d.deferred)+" 只":""].filter(Boolean).join("，");
  daily.append(mk("p","D "+date(d.D)+" · "+reason+" · 已退出 "+d.settled+" 只，确认未买 "+d.no_fill+" 只。","caption"));
 }
 box.append(daily);
 const partial=curDays.map(d=>[avg(nums(d.rows.filter(r=>r.profit_rank<=10))),avg(nums(d.rows))]).filter(([a,b])=>finite(a)&&finite(b));
 const onlyTop=avg(partial.map(x=>x[0])),onlyPool=avg(partial.map(x=>x[1]));
 pair.settled_only={days:partial.length,top10:onlyTop,full_pool:onlyPool,difference:partial.length?onlyTop-onlyPool:null};
 const more=mk("details",undefined,"strip");
 add(more,mk("summary","仅查看已结算成交的探索性对照"),mk("p","两组均有已结算成交的日期 "+partial.length+" 天 · 前十 "+percent(onlyTop)+" · 同日全池 "+percent(onlyPool)+"。仅对已结算成交等权，排除未成交和待核项，覆盖差异可能影响比较。","caption"));box.append(more);
}
async function promotionView(){try{
 const m=await read("model-profile.json");if(m.schema!=="dc30.model-profile.v1"||!Array.isArray(m.evidence))throw Error();
 const host=$("promotionView");host.replaceChildren();for(const e of m.evidence.filter(x=>x.scope==="forward")){
 const wrap=mk("div",undefined,"modelEvidence");add(wrap,mk("p",e.version+" · D "+date(e.first)+" 至 "+date(e.last),"caption"),mk("p","晋级前十封二板 "+e.promo10_hits+" / "+e.promo10_known+" · 全池封二板 "+e.promo_hits+" / "+e.promo_known+" · Brier 分数 "+(finite(e.brier)?e.brier.toFixed(3):"—")));host.append(wrap);}
 host.append(mk("p","分母为已有 T 日收盘结果的候选。Brier 分数衡量晋级预测概率与实际结果的偏差，越低越好。数据截至 "+date(m.as_of)+"。","caption"),link("查看完整晋级统计","../../../promotion.html"));
 }catch{txt("promotionView","晋级模型档案暂不可核验。");}}
const filesByDay=new Map();
const fieldNames={d_gap:"开盘缺口",opens:"开板次数",first:"首次封板时点",last:"最后封板时点",seal_ratio:"封单比例",turnover:"换手",log_amount:"对数成交额",vol_ratio5:"5日量比",vol_ratio20:"20日量比",amount_ratio5:"5日额比",amount_ratio20:"20日额比",bias5:"5日乖离率",bias10:"10日乖离率",bias20:"20日乖离率",bias30:"30日乖离率",bias60:"60日乖离率",macd_dif_pct:"MACD 快慢线差值",macd_dea_pct:"MACD 信号线",macd_hist_pct:"MACD 柱值",kdj_j:"KDJ 的 J 值"};
function sampleFile(path){if(!filesByDay.has(path)){filesByDay.set(path,read("forward-training/"+path).catch(e=>{filesByDay.delete(path);throw e;}));}return filesByDay.get(path);}
function addForwardEvidence(details,r){
 if(r.kind!=="READY"&&!r.ranking_origin)return;
 const note=mk("p","展开后读取 D 日输入和最新核验结果。","caption");details.append(note);
 details.addEventListener("toggle",async()=>{
 if(!details.open||note.dataset.done)return;
 const day=coverageIndex?.days.find(d=>d.D===r.D);
 if(!day){note.textContent="该日采集索引暂不可核验。";return;}
 note.dataset.done="yes";
 const rev=day.revisions.at(-1);
 const [ff,ll]=await Promise.allSettled([day.feature_path?sampleFile(day.feature_path):Promise.resolve(null),sampleFile(rev.path)]);
 const f=ff.value,l=ll.value,fr=f?.D===r.D&&f.schema==="dc30.forward.features.v1"&&f.model_version===(r.official_version||r.model_version)?f.rows.find(x=>x.code===r.code):null;
 const result=l?.D===r.D&&l.schema==="dc30.forward.labels.v1"&&l.rows_sha256===rev.rows_sha256?l.rows.find(x=>x.code===r.code):null;
 note.textContent=fr?("D 日"+(day.origin==="at_freeze"?"出榜时采集":"按原版本重建")+" · 行业 "+(fr.context?.industry||"未知")+" · 原始输入有值 "+Object.values(fr.inputs||{}).filter(finite).length+" / "+Object.keys(fr.inputs||{}).length):"D 日输入暂不可核验。";
 if(fr?.prediction){
  const basis=r.model_version===rank4?"原盈利排名 "+(fr.prediction.base_profit_rank??"—")+" · 盈4修正 "+percent(fr.prediction.rank4_score_adjustment):modelName(r.model_version)+(r.model_version===mx04s?" · 参考分 ":" · 盈利分 ")+percent(r.profit_score);
  details.append(mk("p",basis+" · "+(originLabel[r.ranking_origin]||"正式")+"排名 "+r.profit_rank));
 }
 if(result){details.append(mk("p","T 收盘晋级 "+(result.promoted===true?"已封二板":result.promoted===false?"未封二板":"待核验")+" · T 日涨跌 "+percent(result.t_close_change)+" · 计划退出日席位净收益 "+percent(result.seat_net_return)));}
 else details.append(mk("p","逐股结果版本暂不可核验。"));
 if(fr?.inputs){const sub=mk("details");sub.append(mk("summary","查看逐项输入"));const dl=mk("dl",undefined,"infoList");for(const [k,v] of Object.entries(fr.inputs)){add(dl,mk("dt",fieldNames[k]||k),mk("dd",finite(v)?String(Number(v.toPrecision(6))):"缺观测"));}sub.append(dl);details.append(sub);}
 });
}
function evidenceDetails(r){
 const d=mk("details",undefined,"eDetail");d.append(mk("summary","查看"));
 if(r.model_version===mx04s)d.append(mk("p",mx04sDetail(r)),mk("p","SD01 对照 · "+sd01Legs(r)));
 if(r.model_version===sd01)d.append(mk("p",sd01Legs(r)));
 if(r.ranking_origin)d.append(mk("p",modelName(r.model_version)+" · "+originLabel[r.ranking_origin]+(r.mx04s_profit_rank?" · MX04-S 盈"+r.mx04s_profit_rank:"")));
 const fields=[["正式榜版本",r.official_version||r.model_version],["T 竞价日",date(r.T)],["计划退出日",date(r.U)],["买入价",finite(r.buy_price)?r.buy_price.toFixed(2):"待核验"],["卖出价",finite(r.sell_price)?r.sell_price.toFixed(2):"待核验"],["分钟线结束",r.bar_end||"待核验"]];
 if(r.sell_date)fields.push(["实际模拟退出",date(r.sell_date)+" "+(r.sell_time||"")]);
 if(r.maturity_status)fields.push(["计划退出日状态",statusLabel(r.maturity_status)]);
 if(r.reason)fields.push(["依据",reasons[r.reason]||r.reason]);for(const [key,v] of fields)d.append(mk("p",key+"　"+v));
 add(d,links(link("信号日原榜",new URL("days/"+r.D+".json",root)),link("计划退出日证据",new URL("exits/"+r.D+".json",root))));
 if(typeof r.final_exit_path==="string"&&new RegExp("^exit-study/"+r.D+"-[a-f0-9]{20}\\.json$").test(r.final_exit_path))d.append(link("最终退出证据",new URL(r.final_exit_path,root)));
 if(r.kind==="BACKTEST"&&r.ranking_origin)d.append(link("下载 MX04-S 回放名次",new URL("mx04s-replay.json",root)));
 addForwardEvidence(d,r);return d;
}
function drawEvidence(){if(!dataset)return;const word=$("query").value.trim().toLowerCase(),status=$("rowStatus").value,rank=$("rankFilter").value;
 visibleRows=allRows.filter(r=>(!word||(r.code+" "+(r.name||"")).toLowerCase().includes(word))&&(!status||(r.status||"UNKNOWN")===status)&&(!rank||r.profit_rank===Number(rank)));
 if($("evidenceDay").value)visibleRows=visibleRows.filter(r=>r.D===$("evidenceDay").value);
 const pages=Math.max(1,Math.ceil(visibleRows.length/pageSize));pg=Math.max(1,Math.min(pg,pages));const tb=$("evidenceBody");tb.replaceChildren();
 for(const r of visibleRows.slice((pg-1)*pageSize,pg*pageSize)){const tr=mk("tr"),result=isSettled(r)?r.net_return:null,more=mk("td");
 more.append(evidenceDetails(r));add(tr,mk("td",date(r.D)),markDualTopTen(mk("td",r.code+" "+(r.name||"")),r.profit_rank,r.promotion_rank),mk("td","盈"+r.profit_rank+(r.model_version===mx04s&&r.mx04s_role?" · "+r.mx04s_role:"")),mk("td",percent(r.profit_score),direction(r.profit_score)),mk("td","晋"+r.promotion_rank),mk("td",percent(r.promotion_probability,false)),mk("td",statusLabel(r.status==="SETTLED"&&!isSettled(r)?"UNKNOWN":r.status)),mk("td",percent(result),direction(result)),mk("td",money(result===null?(r.status==="NO_FILL"?0:null):result*stakeCny),direction(result)),more);tb.append(tr);}
 txt("pagerInfo",visibleRows.length?"共 "+visibleRows.length+" 条 · 第 "+pg+" / "+pages+" 页":"当前筛选下没有记录");$("previous").disabled=pg<=1;$("next").disabled=pg>=pages;
}
function modelView(){
 const m=dataset.model, deployed=deployedModel(dataset), mx=m.mx04s_release||(deployed?.id===mx04s?deployed:null);
 const filled=m.id===original057, active=m.sd01_release, latestSD=m.id===sd01;
 const profitArtifact=latestSD?sd01Manifest:filled?repo+"/blob/main/cascade/artifacts/original-057.json":artifact;
 const featureBox=$("featureList");featureBox.replaceChildren();
 if(mx){
  const section=mk("details");
  section.append(mk("summary",modelName(mx04s)+" · 提名与分工"),mk("p",mx.formula,"caption"),
   mk("p",mx04sBasis,"caption"),links(link("查看 MX04-S 冻结清单",mx04sManifest)));
  featureBox.append(section);
 }
 if(active){
  const section=mk("details");
  section.append(mk("summary",modelName(sd01)+" · "+active.feature_count+" 项输入"),
   mk("p","D 日分钟数据不足时保留缺值，股票仍在全池排名。原始字段覆盖与模型衍生输入分别统计。","caption"),
   links(link("查看 SD01 冻结清单",sd01Manifest)));
  featureBox.append(section);
 }
 const lists=[["晋级模型 · 直方图梯度提升",m.promotion_features]];
 if(!latestSD&&m.id!==mx04s)lists.unshift([modelName(m.id)+" · 岭回归",m.features]);
 for(const [title,fields] of lists){
  const list=Array.isArray(fields)?fields.filter(v=>typeof v==="string"):[];
  const section=mk("details");section.append(mk("summary",title+" · "+list.length+" 个登记输入"));
  const tags=mk("div",undefined,"fieldList");for(const name of list)tags.append(mk("code",name));add(section,tags,links(link("查看冻结模型与字段",fields===m.features?profitArtifact:artifact)));featureBox.append(section);
 }
 const contexts=mk("div",undefined,"featureContext");
 contexts.append(mk("h3","D 日扩展特征"),mk("p","每日另存行业、池内成交额占比、换手率、竞价行情、尾盘封板、开板回封和分钟量价等信息。逐股可用性以当日特征档案为准。","caption"));
 featureBox.append(contexts);
 featureBox.append(mk("p","前瞻采集区提供逐股原始输入和覆盖情况。缺少观测的字段保留为空。","muted"),links(link("基础模型特征来源",artifact)));
 const host=$("modelInfo");host.replaceChildren();const dl=mk("dl",undefined,"infoList"),val=v=>v==null?"未登记":String(v);
 const appendFacts=items=>{for(const [k,v] of items)add(dl,mk("dt",k),mk("dd",val(v)));};
 if(deployed)appendFacts([["当前出榜模型",modelName(deployed.id)]]);
 if(mx)appendFacts([...mx04sFacts(mx),["MX04-S 清单 SHA-256",mx.sha256]]);
 if(active)appendFacts([...sd01Facts(active).map(([k,v])=>[mx?"SD01 · "+k:k,v]),["SD01 清单 SHA-256",active.sha256]]);
 appendFacts([["最近榜单版本",m.id],["最近榜单版本生效日",date((m.official_profit_release?.id===m.id&&m.official_profit_release.effective_from)||m.effective_from)],["基础模型版本",m.base_id||m.id],["晋级模型训练",val(m.promotion_fit_rows)+" 条拟合，"+val(m.promotion_calibration_rows)+" 条概率校准"],["现行 T+1 退出指令",m.scheduled_exit_clock||"待核验"],["往返交易成本",percent(m.round_trip_cost,false)]]);
 if(!latestSD&&m.id!==mx04s)appendFacts([["最近榜单训练截止",date(m.training_end)],["最近榜单盈利训练",val(m.profit_training_rows)+" 条 / "+val(m.profit_training_days)+" 个信号日"],["训练标签",filled?"已买入并退出的扣费净收益":val(m.verified_sells)+" 条已核验卖出，"+val(m.verified_no_fills)+" 条已核验未成交"],["岭回归正则化参数",m.ridge_alpha],["最近榜单训练退出时点",m.exit_clock],["冻结模型 SHA-256",m.artifact_sha256]]);
 const source=links(link("基础模型",artifact),link("基础模型训练程序",repo+"/blob/main/cascade/train.py"),link("研究数据",new URL("profit-research.json",root)));
 if(mx)source.append(link("MX04-S 冻结清单",mx04sManifest));
 if(active)source.append(link("SD01 冻结清单",sd01Manifest));
 const next=m.original_057_release;
 if(next){
  appendFacts([["原版 057 对照",next.id],["057 冻结训练",next.training_rows+" 笔已退出交易 · "+next.training_days+" 个信号日 · 标签截至 "+date(next.training_end)],["057 拟合退出时点",next.fit_exit_clock],["057 权重 SHA-256",next.sha256]]);
  source.append(link("原版 057 冻结权重",repo+"/blob/main/cascade/artifacts/original-057.json"));
 }
 const r4=m.rank4_release||(m.official_profit_release?.id===rank4?m.official_profit_release:null);
 if(r4){for(const [k,v] of [["盈4盈利模型",r4.id],["盈4生效信号日",date(r4.effective_from)],["修正权重",percent(r4.weight,false)],["早期盈4训练样本",r4.training_rows+" 个，结算截至 "+date(r4.training_end)],["修正层数据来源",r4.training_origin],["盈4模型 SHA-256",r4.sha256]])add(dl,mk("dt",k),mk("dd",String(v)));source.append(link("查看盈4冻结权重",repo+"/blob/main/cascade/artifacts/rank4-residual-v2.json"));}
 if(m.source_repo==="njedu2023-prog/a-share-top3-data"&&/^[a-f0-9]{40}$/i.test(m.source_sha||""))source.append(link("最近冻结榜训练数据版本","https://github.com/"+m.source_repo+"/tree/"+m.source_sha));add(host,dl,source,mk("p","本页展示已发布的模型与证据，不会触发训练、升级或下单。","muted"));
}
function exportData(){if(!dataset)return;
 const payload={schema:"dc30.profit-research.export.v1",as_of:dataset.as_of,scope,dual_comparison:pairedReport,filters:{model_version:shownModel(),paired_control:selectedControl(),year:$("year").value,month:$("month").value,from:infoDate("from"),to:infoDate("to"),query:$("query").value,rank:$("rankFilter").value,status:$("rowStatus").value,evidence_day:$("evidenceDay").value},archive_months_unavailable:missing,used_pages_fallback:fallbackUsed,archive_digest_unavailable:unverifiedDigest,
 signal_dates:curDays.map(d=>d.D),ranks,rank_summary:rankSummary,comparison:pair,evidence:visibleRows,model:dataset.model,mx04s_replay:scope==="BACKTEST"?dataset.mx04s_replay:undefined};
 const blob=new Blob([JSON.stringify(payload,null,2)],{type:"application/json;charset=utf-8"}),url=URL.createObjectURL(blob),anchor=link("下载",url);anchor.download="DC30-盈利研究-"+scope+"-"+(dataset.as_of||"数据")+".json";document.body.append(anchor);anchor.click();anchor.remove();setTimeout(()=>URL.revokeObjectURL(url),30000);
}
function clear(){for(const id of ["version","year","month","from","to","query","rowStatus","rankFilter","evidenceDay"])$(id).value="";pg=1;}
$("forward").onclick=()=>switchScope("READY");
$("replay").onclick=()=>switchScope("BACKTEST");
$("resetFilters").onclick=()=>{clear();draw();};
$("latestMonth").onclick=()=>{const latest=inScope()[0];if(latest){$("year").value="";periodOptions();$("from").value="";$("to").value="";$("month").value=latest.D.slice(0,6);draw();}};
for(const id of ["version","year","month","from","to"])$(id).onchange=draw;
for(const id of ["rowStatus","rankFilter","evidenceDay"])$(id).onchange=()=>{pg=1;drawEvidence();};
$("query").oninput=()=>{pg=1;drawEvidence();};
$("previous").onclick=()=>{pg--;drawEvidence();};$("next").onclick=()=>{pg++;drawEvidence();};$("exportJson").onclick=exportData;
const tabs=[...document.querySelectorAll(".sections a")];
function activeNav(){const current=[...tabs].reverse().find(a=>document.querySelector(a.hash).getBoundingClientRect().top<=95)||tabs[0];for(const a of tabs){if(a===current)a.setAttribute("aria-current","location");else a.removeAttribute("aria-current");}}
const studyCache=new Map();
async function showSwaps(host,day,rev){
 host.textContent="正在读取换股明细…";
 try{
  const key=rev.sha256;
  if(!studyCache.has(key))studyCache.set(key,read("exit-study/"+rev.path,key,true).catch(e=>{studyCache.delete(key);throw e;}));
  const doc=await studyCache.get(key);
  if(doc.D!==day.D||doc.as_of!==rev.as_of||doc.model!==day.model||doc.rows.length!==day.groups.pool.n)throw Error();
  const rows=doc.rows, cap=Math.min(10,rows.length);
  const valid=k=>rows.map(r=>r[k]).sort((a,b)=>a-b).every((n,i)=>n===i+1);
  if(!valid("profit_rank")||!valid("base_profit_rank")||new Set(rows.map(r=>r.code)).size!==rows.length)throw Error();
  const inc=rows.filter(r=>r.profit_rank<=cap&&r.base_profit_rank>cap).sort((a,b)=>a.profit_rank-b.profit_rank);
  const out=rows.filter(r=>r.profit_rank>cap&&r.base_profit_rank<=cap).sort((a,b)=>a.base_profit_rank-b.base_profit_rank);
  const closed=rows.filter(r=>r.profit_rank<=cap&&r.final_status==="SETTLED"&&finite(r.filled_net));
  const worst=closed.reduce((a,r)=>!a||a.filled_net>r.filled_net?r:a,null);
  host.replaceChildren(mk("h3",modelName(day.model)+"相对基础榜换了哪些股票"));
  if(worst){const line=mk("p","正式前十最差已退出一笔　"+worst.name,"caption");markDualTopTen(line,worst.profit_rank,worst.promotion_rank);line.append(" "+percent(worst.filled_net));host.append(line);}
  if(!inc.length){host.append(mk("p","两版前十成员相同。","caption"));return;}
  const complete=[...inc,...out].every(r=>finite(r.seat_net)), delta=complete?avg(inc.map(r=>r.seat_net))-avg(out.map(r=>r.seat_net)):null;
  host.append(mk("p","换入、换出各 "+inc.length+" 只。"+(complete?"两组平均席位净收益相差 "+percent(delta)+"（换入减换出）。":"仍有待核验或未到期席位，两组收益差待定。"),"caption"));
  const table=mk("table"),h=table.createTHead().insertRow(),b=table.createTBody();
  for(const label of ["变动","股票","基础 → 正式","最终状态","席位净收益"])h.append(mk("th",label));
  for(const [k,list] of [["换入",inc],["换出",out]])for(const r of list){
   const tr=b.insertRow();tr.insertCell().textContent=k;const stock=tr.insertCell();stock.textContent=r.name;markDualTopTen(stock,r.profit_rank,r.promotion_rank);stock.append(" "+r.code);
   for(const v of [r.base_profit_rank+" → "+r.profit_rank,statusLabel(r.final_status),percent(r.seat_net)])tr.insertCell().textContent=v;
   tr.lastElementChild.className=direction(r.seat_net);
  }
  const wrap=mk("div",undefined,"scroll");wrap.tabIndex=0;wrap.append(table);host.append(wrap);
 }catch{host.textContent="换股逐股证据暂不可核验。";}
}
async function showWindowCoverage(host,day){
 try{
  const w=await read("forward-training/windows/"+day.D+".json");
  if(w.D!==day.D||w.schema!=="dc30.research-windows.v1"||Object.keys(w.rows).length!==day.groups.pool.n)throw Error();
  const labels={vol_ratio20:"20日量比",amount_ratio20:"20日额比",bias20:"20日均线偏离",bias30:"30日均线偏离",bias60:"60日均线偏离",macd_dif_pct:"MACD DIF",macd_dea_pct:"MACD DEA",macd_hist_pct:"MACD 柱"};
  host.append(mk("p",Object.entries(labels).map(([k,l])=>l+" "+w.coverage[k]+"/"+day.groups.pool.n).join("　"),"caption"));
  host.append(mk("p",(w.origin==="daily_capture"?"当次出榜采集":"出榜后按原上游版本补建")+" · "+w.observed_at+" · 只用于研究。","caption"));
 }catch{host.append(mk("p","该日暂无可核验的补充窗口记录。","caption"));}
}

const exitGroups=[["profit10","正式盈利前十"],["base10","基础盈利前十"],["promotion10","晋级前十"],["pool","全池等权"]];
const exitCounts=["n","closed","positive","no_fill","unknown","holding","deferred","awaiting_entry","unverified"];
const ratio=(sum,n)=>n?sum/n:null;

function exitCard(host,label,value,caption,cls=""){
 const el=mk("div");el.append(mk("small",label),mk("strong",value,cls),mk("small",caption));host.append(el);
}
function historyTotals(cohorts,cutoff){
 const groups=Object.fromEntries(exitGroups.map(([key])=>[key,Object.fromEntries([...exitCounts,"net_sum"].map(k=>[k,0]))]));
 const spreads=[];
 let minuteEligible=0,minuteChecked=0,minuteComplete=0,lastExit=null;
 for(const d of cohorts){
  const snap=d.exit_history.snapshots.findLast(s=>s.as_of<=cutoff);
  for(const [key] of exitGroups){
   const g=groups[key],n=d.groups[key].n;
   if(!snap){g.n+=n;g.unverified+=n;g.unknown+=n;continue;}
   const v=snap.groups[key];
   if(!v||!exitCounts.every(k=>Number.isInteger(v[k])&&v[k]>=0)||v.n!==n||!finite(v.net_sum)||
     v.closed+v.no_fill+v.unknown!==n||v.positive>v.closed||v.deferred>v.holding||
     v.holding+v.awaiting_entry+v.unverified!==v.unknown)throw Error("退出分组记录不完整");
   for(const k of exitCounts)g[k]+=v[k];
   g.net_sum+=v.net_sum;
  }
  if(d.T&&d.T<=cutoff){
   minuteEligible+=d.groups.pool.n;
   if(snap){
    if(!Number.isInteger(snap.t_checked)||!Number.isInteger(snap.t_complete)||snap.t_complete<0||
      snap.t_complete>snap.t_checked||snap.t_checked>d.groups.pool.n)throw Error("分钟覆盖记录不完整");
    minuteChecked+=snap.t_checked;minuteComplete+=snap.t_complete;
   }
  }
  if(snap){
   for(const actual of snap.exit_dates){
    if(!dateRx.test(actual)||actual>cutoff)throw Error("实际退出日期与档案不符");
    if(!lastExit||actual>lastExit)lastExit=actual;
   }
   const {profit10:top,pool}=snap.groups;
   if(top.n&&pool.n&&!top.unknown&&!pool.unknown)spreads.push(top.net_sum/top.n-pool.net_sum/pool.n);
  }
 }
 return {groups,spreads,minuteEligible,minuteChecked,minuteComplete,lastExit};
}
function drawExitHistory(host,ds){
 const start=$("studyStart"),end=$("studyEnd");
 const dates=ds.map(d=>d.D).sort();
 opt(start,dates.map(d=>[d,date(d)]),dates.length?"最早 · "+date(dates[0]):"暂无名单");start.disabled=!dates.length;
 const from=start.value||dates[0],eligible=ds.filter(d=>d.D>=from);
 const ready=eligible.every(d=>Array.isArray(d.exit_history?.snapshots)&&Array.isArray(d.exit_history?.exit_dates));
 const exits=ready?[...new Set(eligible.flatMap(d=>d.exit_history.exit_dates))].sort():[];
 const latest=exits.at(-1);
 opt(end,exits.slice().reverse().map(d=>[d,date(d)]),latest?"跟随最新 · "+date(latest):"跟随最新 · 暂无退出");end.disabled=!latest;
 if(!ds.length){txt("studyStatus",scope==="READY"?"所选区间暂无正式前瞻样本。":"此项仅跟踪正式冻结名单。");return;}
 if(!ready||exitStudy.as_of!==dataset.as_of||missing.length||curDays.length!==ds.length){
  txt("studyStatus","当前范围的冻结名单与退出档案尚未同步完整，等待核验。");return;
 }
 const cutoff=end.value||exitStudy.as_of;
 const selected=eligible.filter(d=>d.D<=cutoff);
 let totals;
 try{totals=historyTotals(selected,cutoff);}catch{txt("studyStatus","累计退出记录暂不可核验。");return;}
 const {groups,spreads,minuteEligible,minuteChecked,minuteComplete,lastExit}=totals;
 const f=groups.profit10,p=groups.pool,known=f.closed+f.no_fill;
 const seat=ratio(f.net_sum,known),win=ratio(f.positive,f.closed),filled=ratio(p.net_sum,p.closed);
 txt("studyStatus","D 名单自 "+date(from)+" 起 · "+selected.length+" 个信号日 · "+
   (end.value?"所选截止日 "+date(cutoff)+" · ":"")+"前十最新实际退出日 "+(lastExit?date(lastExit):"暂无")+" · 档案核验截至 "+date(exitStudy.as_of));
 const cards=mk("div",undefined,"exitCards");
 exitCard(cards,"盈利前十 · 已核实每席平均净收益",percent(seat),known+" / "+f.n+" 席已核实",direction(seat));
 exitCard(cards,"盈利前十 · 已退出胜率",percent(win,false),f.positive+" 笔盈利 / "+f.closed+" 笔已退出");
 exitCard(cards,"同日全池 · 已退出平均净收益",percent(filled),p.closed+" / "+p.n+" 席已退出",direction(filled));
 exitCard(cards,"全池 T 日分钟覆盖",minuteChecked?minuteComplete+" / "+minuteEligible:"—",
   "T 日已到 "+minuteEligible+" 席，已核验 "+minuteChecked+" 席，每席要求 240 分钟");
 host.append(cards);
 const t=mk("table"),h=t.createTHead().insertRow(),b=t.createTBody();
 for(const label of ["冻结排名","已退出 / 入选","确认未买","待买入","持仓（含受限）","待核验","盈利 / 已退出","已退出平均净收益","对照净收益"])h.append(mk("th",label));
 for(const [key,label] of exitGroups){
  const v=groups[key],tr=b.insertRow(),closedMean=ratio(v.net_sum,v.closed);
  for(const x of [label,v.closed+" / "+v.n,v.no_fill,v.awaiting_entry,v.holding+"（"+v.deferred+"）",v.unverified,v.positive+" / "+v.closed])tr.insertCell().textContent=x;
  for(const value of [closedMean,key==="promotion10"?closedMean:ratio(v.net_sum,v.closed+v.no_fill)]){
   const td=tr.insertCell();td.textContent=percent(value);td.className=direction(value);
  }
 }
 const scroll=mk("div",undefined,"scroll");scroll.tabIndex=0;scroll.append(t);host.append(scroll);
 const spread=avg(spreads);
 host.append(mk("p",spreads.length?spreads.length+" 个全池结果完整的信号日，盈利前十较同日全池平均 "+
   (spread>0?"+":"")+(spread*100).toFixed(2)+" 个百分点。":"暂无全池席位结果完整的可比日。","caption"));
 host.append(mk("p","胜率和成交收益按已退出笔数计算。席位均值包含已退出和确认未买的席位，未买计零。晋级前十的对照净收益只计已退出交易。与全池的收益差按完整信号日等权。","caption"));
 host.append(mk("p",end.value?"本次使用所选截止日及以前的核验记录。":"跟随最新时，累计覆盖至档案核验日，计入补录的顺延退出和新名单。","caption"));
}

let exitStudy=null;
async function loadExitStudy(){
 try {
  const j=await read("exit-study/index.json");
  if(j.schema!=="dc30.profit-exit-study.v1"||!dateRx.test(j.as_of)||!Array.isArray(j.days)||
     !j.days.every(d=>dateRx.test(d.D)&&d.groups?.pool&&d.groups?.profit10&&d.revisions?.length))throw Error();
  if(exitStudy?.as_of>j.as_of||exitStudy&&JSON.stringify(exitStudy)===JSON.stringify(j))return;
  exitStudy=j;drawExitStudy();
 }catch{if(!exitStudy)txt("studyStatus","退出验证数据暂未读到，请稍后刷新。");}
}
function drawExitStudy(){
 if(!exitStudy||!dataset)return;
 const keys=new Set(curDays.map(d=>d.D)),sel=$("studyDay"),host=$("studyResult");
 const official=scope==="READY"&&!selectedControl();
 $("studyHistory").closest(".actions").hidden=!official;
 $("studyPeriod").hidden=!official||$("studyHistory").getAttribute("aria-pressed")!=="true";
 if(!official){
  sel.replaceChildren();sel.disabled=true;host.replaceChildren();
  txt("studyStatus","这里仅跟踪当日正式榜。"+stateWord()+"的退出结果见上方排名表现和下方逐股证据。");return;
 }
 const ds=exitStudy.days.filter(d=>scope==="READY"&&keys.has(d.D)).sort((a,b)=>b.D.localeCompare(a.D));
 const old=sel.value;sel.replaceChildren(...ds.map(d=>new Option(date(d.D),d.D)));
 const d=ds.find(x=>x.D===old)||ds.find(x=>x.U&&x.U<=exitStudy.as_of)||ds[0];
 host.replaceChildren();sel.disabled=!d;
 if(d)sel.value=d.D;
 if($("studyHistory").getAttribute("aria-pressed")==="true"){drawExitHistory(host,ds);return;}
 if(!d){txt("studyStatus",scope==="READY"?"所选区间暂无正式前瞻样本。":"此项仅跟踪正式冻结名单。");return;}
 const f=d.groups.profit10,p=d.groups.pool;
 const comparable=ds.filter(x=>finite(x.groups.pool.seat_mean)&&finite(x.groups.profit10.seat_mean));
 const gap=avg(comparable.map(x=>x.groups.profit10.seat_mean-x.groups.pool.seat_mean));
 txt("studyStatus","T 买入日 "+date(d.T)+" · 计划退出日 "+date(d.U)+" "+(d.exit_clock||curDays.find(x=>x.D===d.D)?.exit_clock||"时点待核")+" · 数据截至 "+date(exitStudy.as_of)+" · "+(d.origin==="at_freeze"?"D 日出榜时采集":d.origin==="pinned_reconstruction"?"D 日特征按冻结版本重建":"D 日特征待核验"));
 const cards=mk("div",undefined,"exitCards");
 exitCard(cards,"盈利前十 · 每席平均净收益",percent(f.seat_mean),(f.n-f.unknown)+" / "+f.n+" 席结果已核实",direction(f.seat_mean));
 exitCard(cards,"盈利前十 · 已退出胜率",percent(f.closed?f.positive/f.closed:null,false),f.positive+" 笔盈利 / "+f.closed+" 笔已退出");
 exitCard(cards,"同日全池 · 已退出平均净收益",percent(p.closed_mean),p.closed+" / "+p.n+" 只已退出",direction(p.closed_mean));
 exitCard(cards,"全池 T 日分钟覆盖",d.T&&d.T<=exitStudy.as_of?d.t_complete+" / "+p.n:"待 T 日","每只核对 240 个分钟时点");
 host.append(cards);
 host.append(mk("p","全池 "+p.n+" 只，已退出 "+p.closed+" 只，确认未买 "+p.no_fill+" 只，退出受限 "+p.deferred+" 只，其余待到期或待核验 "+(p.unknown-p.deferred)+" 只。","caption"));
 const cmp=mk("p",comparable.length?"所选区间有 "+comparable.length+" 个完整可比日，盈利前十较全池平均 "+percent(gap)+"。":"所选区间暂无全池结果齐全的可比日，暂不计算前十超额。","caption");host.append(cmp);
 const det=mk("details",undefined,"strip");det.open=true;det.append(mk("summary","排名对照、收益分段与逐股数据"));
 const tbl=mk("table"),head=tbl.createTHead().insertRow(),body=tbl.createTBody();
 for(const v of ["同日排序","已退出 / 入选","确认未买","盈利 / 已退出","已退出平均净收益","对照净收益"])head.append(mk("th",v));
 for(const [group,label] of exitGroups){
  const v=d.groups[group],tr=body.insertRow();
  // Retain the frozen cohort count. A complete promotion comparison excludes unfilled seats.
  const comparison=group==="promotion10"?(v.closed>0&&v.unknown===0?v.closed_mean:null):v.seat_mean;
  for(const a of [label,v.closed+" / "+v.n,v.no_fill,v.positive+" / "+v.closed])tr.insertCell().textContent=a;
  for(const value of [v.closed_mean,comparison]){const td=tr.insertCell();td.textContent=percent(value);td.className=direction(value);}
 }
 const scroll=mk("div",undefined,"scroll");scroll.tabIndex=0;scroll.append(tbl);det.append(scroll);
 const legs=mk("p","盈利前十有 "+f.matched+" 笔可按相同交易拆分。买入至 T 收盘 "+percent(f.legs.entry_to_t_close)+"，隔夜至退出日开盘 "+percent(f.legs.overnight)+"，开盘至当日退出 "+percent(f.legs.u_open_to_exit)+"。","caption");
 det.append(legs,mk("p","净收益已扣往返费用。分段为同组交易的平均毛收益，不可直接相加。晋级前十的对照净收益仅计已买入并退出的交易，确认未买直接排除。其余三组按入选席位等权，确认未买记零。有结果待核或尚未退出时，全组对照净收益保留为空。延后退出计入最终模拟收益。","caption"));
 const last=d.revisions[d.revisions.length-1];if(new RegExp("^"+d.D+"-[a-f0-9]{20}\\.json$").test(last.path)){
  const swaps=mk("div");host.append(swaps);void showSwaps(swaps,d,last);
  const wins=mk("details",undefined,"strip");wins.append(mk("summary","研究补充窗口覆盖"));host.append(wins);
  wins.addEventListener("toggle",()=>{if(wins.open&&!wins.dataset.loaded){wins.dataset.loaded="1";void showWindowCoverage(wins,d);}});
  det.append(links(link("查看全池逐股数据 ↗",new URL("exit-study/"+last.path,publicSite?rawRoot:root)),link("查看出榜时的名单 ↗","../../../index.html?d="+d.D)));
 }
 host.append(det);
}
for(const id of ["studyDay","studyStart","studyEnd"])$(id).addEventListener("change",drawExitStudy);
$("studyHistory").addEventListener("click",()=>{
 const open=$("studyHistory").getAttribute("aria-pressed")!=="true";
 $("studyHistory").setAttribute("aria-pressed",String(open));
 $("studyPeriod").hidden=!open;$("studyDayControl").hidden=open;
 drawExitStudy();
});

let tick=false;window.addEventListener("scroll",()=>{if(!tick){tick=true;requestAnimationFrame(()=>{activeNav();tick=false;});}},{passive:true});
let refreshing=false;
async function refreshResearch(){
 if(refreshing||document.hidden)return;
 refreshing=true;
 try{await Promise.all([init(),loadExitStudy(),trainingCoverage(),promotionView()]);}finally{refreshing=false;}
}
void refreshResearch();void loadFieldContract();
document.addEventListener("visibilitychange",refreshResearch);setInterval(refreshResearch,60000);
})();
