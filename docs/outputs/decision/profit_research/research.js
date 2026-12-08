"use strict";
(()=>{
const $=id=>document.getElementById(id),mk=(tag,t,cls)=>{const n=document.createElement(tag);if(t!==undefined)n.textContent=t;if(cls)n.className=cls;return n;};
const add=(host,...kids)=>host.append(...kids),txt=(id,t)=>$(id).textContent=t;
const opt=(select,entries,empty)=>{let previous=select.value;select.replaceChildren(new Option(empty,""),...entries.map(([v,t])=>new Option(t,String(v))));if([...select.options].some(x=>x.value===previous))select.value=previous;};
const root=new URL("../../../data/",document.baseURI),finite=Number.isFinite;
const dateRx=/^\d{8}$/,date=x=>dateRx.test(x||"")?x.slice(0,4)+"-"+x.slice(4,6)+"-"+x.slice(6):"待核验";
const nums=a=>a.filter(isSettled).map(r=>r.net_return),avg=a=>a.length?a.reduce((s,v)=>s+v,0)/a.length:null;
const percent=(x,sign=true)=>finite(x)?(x>0&&sign?"+":"")+(x*100).toFixed(2)+"%":"—",direction=x=>finite(x)?x>0?"up":x<0?"down":"":"";
const nameOf={SETTLED:"已结算",PENDING:"未到期",NO_FILL:"未成交",DEFERRED:"到期受限",ENTRY_UNKNOWN:"买入待核",EXIT_UNKNOWN:"退出待核",CALENDAR_PENDING:"日期待核",UNKNOWN:"待核验"};
const reasons={MINUTE_GAP:"缺少退出分钟行情",OPEN_LIMIT_UP:"开盘涨停",T_OPEN_LIMIT_UP:"开盘涨停",NO_CANDIDATE:"当日无该名次"};
const statusLabel=k=>nameOf[k]||"待核验", isSettled=r=>r.status==="SETTLED"&&finite(r.net_return);
const dateKey=v=>v.replaceAll("-",""), infoDate=(id)=>dateKey($(id).value),stateWord=()=>scope==="READY"?"正式前瞻":"历史回放";
const repo="https://github.com/njedu2023-prog/DC30",artifact=repo+"/blob/main/cascade/artifacts/frozen-model.json";
function link(title,url){const a=mk("a",title);a.href=url;return a;}
function links(...a){const n=mk("div",undefined,"linkBar");n.append(...a);return n;}
let dataset=null,days=[],missing=[],scope="READY",pg=1,curDays=[],allRows=[],visibleRows=[],ranks=[],pair=null;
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
async function download(url){const r=await fetch(url,{cache:"no-store",signal:AbortSignal.timeout(15000)});if(!r.ok)throw Error("读取失败");return r.arrayBuffer();}
async function read(path,expected){
 let bytes;
 if(publicSite){try{bytes=await download(new URL(path,rawRoot));}catch{fallbackUsed=true;}}
 if(!bytes)bytes=await download(new URL(path,root));
 if(expected!=null){
  if(typeof expected!=="string"||!/^([0-9a-f]{64})$/i.test(expected))throw Error("归档指纹无效");
  if(globalThis.crypto?.subtle){const dig=new Uint8Array(await crypto.subtle.digest("SHA-256",bytes)),hex=Array.from(dig,n=>n.toString(16).padStart(2,"0")).join("");if(hex.toLowerCase()!==expected.toLowerCase())throw Error("归档指纹不一致");}
  else unverifiedDigest=true;
 }
 return JSON.parse(new TextDecoder().decode(bytes));
}
async function trainingCoverage(){
 try{
  const report=await read("forward-training/index.json");
  if(report.schema!=="dc30.forward.index.v1"||!Array.isArray(report.days))throw Error();
  const ds=report.days, sum=k=>ds.reduce((a,d)=>a+d[k],0);
  const frag=document.createDocumentFragment();
  for(const d of ds.slice().reverse()){
   if(!dateRx.test(d.D)||!["at_freeze","pinned_reconstruction","missing"].includes(d.origin)||
      !Array.isArray(d.revisions)||!d.revisions.length)throw Error();
   const rev=d.revisions.at(-1).path;
   if(!new RegExp("^labels/"+d.D+"-[0-9a-f]{20}\\.json$").test(rev)||
      (d.feature_path!==null&&d.feature_path!=="features/"+d.D+".json"))throw Error();
   const tr=mk("tr"), text=({at_freeze:"出榜时冻结",pinned_reconstruction:"原版本重建",missing:"特征缺失"})[d.origin];
   for(const v of [date(d.D),text,d.feature_rows+" / "+d.n,d.auction_observed,d.promoted_known,d.settled,d.no_fill,d.unknown_profit])tr.append(mk("td",String(v)));
   const td=mk("td");if(d.feature_path)td.append(link("D 特征",new URL("forward-training/"+d.feature_path,root))," · ");
   td.append(link("结果",new URL("forward-training/"+rev,root)));tr.append(td);frag.append(tr);
  }
  $("trainingDays").replaceChildren(frag);
  const latest=ds.filter(d=>d.feature_rows).at(-1);
  if(latest){
   const missing=Object.entries(latest.input_known).filter(([,n])=>n<latest.n);
   txt("trainingMissing","最近一期模型输入覆盖（"+date(latest.D)+"） · "+(missing.length?missing.map(([k,n])=>k+" "+n+"/"+latest.n).join("，"):"全部模型输入均有观测"));
  }
  txt("trainingOverview","截至 "+date(report.as_of)+" · "+ds.length+" 个正式信号日 · 全池 "+sum("n")+" 条 · 出榜时采集 "+ds.filter(d=>d.origin==="at_freeze").reduce((n,d)=>n+d.feature_rows,0)+" 条 · 按原版本重建 "+ds.filter(d=>d.origin==="pinned_reconstruction").reduce((n,d)=>n+d.feature_rows,0)+" 条 · 已核验晋级结果 "+sum("promoted_known")+" 条 · 到期已结算 "+sum("settled")+" 条。");
 }catch{txt("trainingOverview","采集索引暂不可核验。");}
}
async function init(){
 try{
 const base=await read("profit-research.json");if(base?.schema!=="dc30.profit-research.v1"||!Array.isArray(base.days)||!base.model||base.archives!=null&&!Array.isArray(base.archives))throw Error("研究数据格式不符");
 const indexed=new Map(),ingest=(entries)=>{const checked=entries.map(normalizeDay),seen=new Set();for(const d of checked){if(indexed.has(d.D)||seen.has(d.D))throw Error("存在重复的信号日");seen.add(d.D);}for(const d of checked)indexed.set(d.D,d);};ingest(base.days);
 const slices=base.archives||[];let cursor=0;
 async function loadArchives(){while(cursor<slices.length){const file=slices[cursor++];try{
  if(!/^\d{6}$/.test(file?.month)||file.path!=="profit-research/"+file.month+".json")throw Error("归档路径不符");
  const a=await read(file.path,file.sha256);if(a?.schema!=="dc30.profit-research.month.v1"||a.month!==file.month||!Array.isArray(a.days)||a.days.some(d=>!d?.D?.startsWith(a.month))||Number.isInteger(file.day_count)&&a.days.length!==file.day_count||Number.isInteger(file.row_count)&&a.days.reduce((t,d)=>t+d.rows.length,0)!==file.row_count)throw Error("归档与索引不符");
  ingest(a.days);
 }catch{missing.push(/^\d{6}$/.test(file?.month)?file.month:"月份不明");}}}
 await Promise.all(Array.from({length:Math.min(4,slices.length)},loadArchives));dataset=base;days=[...indexed.values()].sort((a,b)=>b.D.localeCompare(a.D));
 txt("asOf","数据截至 "+date(base.as_of));
 const notices=[];if(fallbackUsed)notices.push("最新仓库数据读取失败，已回退到本站静态快照。请核对数据日期。");
 if(missing.length)notices.push("部分月度归档未能核验（"+[...new Set(missing)].sort().join("、")+"），统计与导出仅涵盖已读取的日期。");
 if(unverifiedDigest)notices.push("此浏览器无法校验归档 SHA-256 指纹。");
 if(notices.length)txt("loadState",notices.join(" "));else $("loadState").hidden=true;
 $("exportJson").disabled=false;const release=base.model.official_profit_release;
 const versions=[...new Set([release?.id,...days.map(d=>d.model_version)].filter(Boolean))];
 opt($("version"),versions.map(v=>[v,v===release?.id?"盈4修正版":v===base.model.base_id?"原盈利榜":v]),"全部版本");
 if(release && days.some(d=>d.status==="READY" && d.model_version===release.id))$("version").value=release.id;
 modelView();draw();
 }catch(e){txt("loadState","研究数据暂不可用。"+(e.message||"请稍后刷新")+"。");}
}
function inScope(){return days.filter(d=>d.status===scope&&(!$("version").value||d.model_version===$("version").value));}
function periodOptions(){const scoped=inScope(),uniq=a=>[...new Set(a)].sort().reverse();
 opt($("year"),uniq(scoped.map(d=>d.D.slice(0,4))).map(v=>[v,v]),"全部年份");
 const y=$("year").value;opt($("month"),uniq(scoped.filter(d=>!y||d.D.startsWith(y)).map(d=>d.D.slice(0,6))).map(v=>[v,v.slice(0,4)+"-"+v.slice(4)]),"全部月份");}
function draw(){if(!dataset)return;periodOptions();const a=infoDate("from"),b=infoDate("to"),y=$("year").value,m=$("month").value;
 curDays=inScope().filter(d=>(!y||d.D.startsWith(y))&&(!m||d.D.startsWith(m))&&(!a||d.D>=a)&&(!b||d.D<=b));
 allRows=curDays.flatMap(d=>d.rows.map(row=>({...row,D:d.D,T:d.T,U:d.U,kind:d.status,model_version:d.model_version}))).sort((a,b)=>b.D.localeCompare(a.D)||a.profit_rank-b.profit_rank);
 $("forward").setAttribute("aria-pressed",String(scope==="READY"));$("replay").setAttribute("aria-pressed",String(scope==="BACKTEST"));
 txt("scopeLabel",stateWord());txt("scopeNote",a&&b&&a>b?"起始日期晚于截至日期，请调整区间。":(scope==="READY"?"仅统计正式冻结榜单。":"按历史榜单回放，表现单独计算。")+" 当前范围 "+curDays.length+" 个信号日。");
 const metrics=$("metrics");metrics.replaceChildren();const settled=allRows.filter(isSettled).length;
 for(const [lbl,val] of [["信号日",curDays.length],["全池候选记录",allRows.length],["已结算成交",settled],["未成交",allRows.filter(r=>r.status==="NO_FILL").length]]){const x=mk("div",undefined,"metric");add(x,mk("small",lbl),mk("b",String(val)));metrics.append(x);}
 const coverage=$("dayCoverage");coverage.replaceChildren();const cal=mk("div",undefined,"days");
 for(const d of curDays){const n=d.rows.filter(isSettled).length;cal.append(mk("span",date(d.D)+" · 已结算 "+n+"/"+d.rows.length));}if(!curDays.length)cal.append("当前区间没有该类记录。");coverage.append(cal);
 rankingTable();drawComparison();
 const statuses=[...new Set(allRows.map(r=>r.status||"UNKNOWN"))].sort(),ns=[...new Set(allRows.map(r=>r.profit_rank))].sort((a,b)=>a-b);
 opt($("rowStatus"),statuses.map(k=>[k,statusLabel(k)]),"全部状态");opt($("rankFilter"),ns.map(n=>[n,"盈"+n]),"全部名次");pg=1;drawEvidence();
}
function describe(arr){
 const a=arr.slice().sort((x,y)=>x-y),n=a.length;return {settled:n,win_rate:n?a.filter(x=>x>0).length/n:null,mean:avg(a),median:n?(a[Math.floor((n-1)/2)]+a[Math.floor(n/2)])/2:null,worst:n?a[0]:null};
}
function rankingTable(){ranks=[];const tb=$("rankBody");tb.replaceChildren();
 for(let rank=1;rank<=10;rank++){const rows=allRows.filter(r=>r.profit_rank===rank),s={rank,candidates:rows.length,...describe(nums(rows))};ranks.push(s);
 const tr=mk("tr");add(tr,mk("td","盈"+rank),mk("td",s.candidates),mk("td",s.settled),mk("td",percent(s.win_rate,false)),...["mean","median","worst"].map(k=>mk("td",percent(s[k]),direction(s[k]))));tb.append(tr);}
}
function drawComparison(){const p=[];for(const d of curDays){const t=nums(d.rows.filter(r=>r.profit_rank<=10)),f=nums(d.rows);if(t.length&&f.length)p.push([avg(t),avg(f)]);}
 const top=avg(p.map(x=>x[0])),pool=avg(p.map(x=>x[1]));pair={days:p.length,top10:top,full_pool:pool,difference:p.length?top-pool:null};
 const box=$("sortingValue");box.replaceChildren(mk("h3","同日对照 · 盈利前十与全池"));const vals=mk("div",undefined,"aggregate");for(const [lbl,value,v] of [["有效比较",p.length+" 天",null],["盈利前十",percent(top),top],["同日全池",percent(pool),pool],["差值",p.length?((top-pool)>0?"+":"")+((top-pool)*100).toFixed(2)+" 个百分点":"—",pair.difference]]){const item=mk("span",lbl);item.append(mk("b",value,direction(v)));vals.append(item);}
 add(box,vals,mk("p","先算各组当日已结算单笔的均值，再对两组均有证据的日期等权平均。全池包含前十。缺失或未成交会影响样本，两组的差值不能当作账户收益。","muted"));
}
function evidenceDetails(r){
 const d=mk("details",undefined,"eDetail");d.append(mk("summary","查看"));
 const fields=[["正式榜版本",r.model_version],["T 竞价日",date(r.T)],["T+1 退出日",date(r.U)],["买入价",finite(r.buy_price)?r.buy_price.toFixed(2):"待核验"],["卖出价",finite(r.sell_price)?r.sell_price.toFixed(2):"待核验"],["分钟线结束",r.bar_end||"待核验"]];
 if(r.reason)fields.push(["依据",reasons[r.reason]||r.reason]);for(const [key,v] of fields)d.append(mk("p",key+"　"+v));
 add(d,links(link("信号日榜单",new URL("days/"+r.D+".json",root)),link("当日退出证据",new URL("exits/"+r.D+".json",root))));return d;
}
function drawEvidence(){if(!dataset)return;const word=$("query").value.trim().toLowerCase(),status=$("rowStatus").value,rank=$("rankFilter").value;
 visibleRows=allRows.filter(r=>(!word||(r.code+" "+(r.name||"")).toLowerCase().includes(word))&&(!status||(r.status||"UNKNOWN")===status)&&(!rank||r.profit_rank===Number(rank)));
 const pages=Math.max(1,Math.ceil(visibleRows.length/pageSize));pg=Math.max(1,Math.min(pg,pages));const tb=$("evidenceBody");tb.replaceChildren();
 for(const r of visibleRows.slice((pg-1)*pageSize,pg*pageSize)){const tr=mk("tr"),result=isSettled(r)?r.net_return:null,more=mk("td");
 more.append(evidenceDetails(r));add(tr,mk("td",date(r.D)),mk("td",r.code+" "+(r.name||"")),mk("td","盈"+r.profit_rank),mk("td",percent(r.profit_score),direction(r.profit_score)),mk("td","晋"+r.promotion_rank),mk("td",percent(r.promotion_probability,false)),mk("td",statusLabel(r.status==="SETTLED"&&!isSettled(r)?"UNKNOWN":r.status)),mk("td",percent(result),direction(result)),more);tb.append(tr);}
 txt("pagerInfo",visibleRows.length?"共 "+visibleRows.length+" 条 · 第 "+pg+" / "+pages+" 页":"当前筛选下没有记录");$("previous").disabled=pg<=1;$("next").disabled=pg>=pages;
}
function modelView(){const m=dataset.model;const featureBox=$("featureList");featureBox.replaceChildren();
 for(const [title,fields] of [["盈利模型 · 岭回归",m.features],["晋级模型 · 直方图梯度提升",m.promotion_features]]){
  const list=Array.isArray(fields)?fields.filter(v=>typeof v==="string"):[];
  const section=mk("details");section.append(mk("summary",title+" · "+list.length+" 个登记输入"));
  const tags=mk("div",undefined,"fieldList");for(const name of list)tags.append(mk("code",name));add(section,tags,links(link("查看冻结模型与字段",artifact)));featureBox.append(section);
 }
 featureBox.append(mk("p","字段名来自冻结模型。逐股输入值、覆盖率及特征贡献未随本数据集发布。","muted"),links(link("模型特征来源",artifact)));
 const host=$("modelInfo");host.replaceChildren();const dl=mk("dl",undefined,"infoList"),val=v=>v==null?"未登记":String(v);
 for(const [k,v] of [["最近榜单版本",m.id],["基础模型版本",m.base_id||m.id],["生效日期",date(m.effective_from)],["训练截止",date(m.training_end)],["盈利模型训练",val(m.profit_training_rows)+" 条 / "+val(m.profit_training_days)+" 个信号日"],["训练标签",val(m.verified_sells)+" 条已核验卖出，"+val(m.verified_no_fills)+" 条已核验未成交"],["晋级模型训练",val(m.promotion_fit_rows)+" 条拟合，"+val(m.promotion_calibration_rows)+" 条概率校准"],["岭回归正则化参数",m.ridge_alpha],["计划退出",m.exit_clock],["往返交易成本",percent(m.round_trip_cost,false)],["冻结模型 SHA-256",m.artifact_sha256]]) add(dl,mk("dt",k),mk("dd",val(v)));
 const source=links(link("冻结模型",artifact),link("模型训练程序",repo+"/blob/main/cascade/train.py"),link("研究数据",new URL("profit-research.json",root)));
 const r4=m.official_profit_release;
 if(r4){for(const [k,v] of [["正式盈利模型",r4.id],["盈4生效信号日",date(r4.effective_from)],["修正权重",percent(r4.weight,false)],["早期盈4训练样本",r4.training_rows+" 个；结算截至 "+date(r4.training_end)],["修正层数据来源",r4.training_origin],["盈4模型 SHA-256",r4.sha256]])add(dl,mk("dt",k),mk("dd",String(v)));source.append(link("查看盈4冻结权重",repo+"/blob/main/cascade/artifacts/rank4-residual-v2.json"));}
 if(m.source_repo==="njedu2023-prog/a-share-top3-data"&&/^[a-f0-9]{40}$/i.test(m.source_sha||""))source.append(link("训练数据版本","https://github.com/"+m.source_repo+"/tree/"+m.source_sha));add(host,dl,source,mk("p","本页展示已发布的模型与证据，不会触发训练、升级或下单。","muted"));
}
function exportData(){if(!dataset)return;
 const payload={schema:"dc30.profit-research.export.v1",as_of:dataset.as_of,scope,filters:{model_version:$("version").value,year:$("year").value,month:$("month").value,from:infoDate("from"),to:infoDate("to"),query:$("query").value,rank:$("rankFilter").value,status:$("rowStatus").value},archive_months_unavailable:missing,used_pages_fallback:fallbackUsed,archive_digest_unavailable:unverifiedDigest,
 signal_dates:curDays.map(d=>d.D),ranks,comparison:pair,evidence:visibleRows,model:dataset.model};
 const blob=new Blob([JSON.stringify(payload,null,2)],{type:"application/json;charset=utf-8"}),url=URL.createObjectURL(blob),anchor=link("下载",url);anchor.download="DC30-盈利研究-"+scope+"-"+(dataset.as_of||"数据")+".json";document.body.append(anchor);anchor.click();anchor.remove();setTimeout(()=>URL.revokeObjectURL(url),30000);
}
function clear(){for(const id of ["version","year","month","from","to","query","rowStatus","rankFilter"])$(id).value="";pg=1;}
$("forward").onclick=()=>{if(scope!=="READY"){scope="READY";clear();draw();}};
$("replay").onclick=()=>{if(scope!=="BACKTEST"){scope="BACKTEST";clear();draw();}};
$("resetFilters").onclick=()=>{clear();draw();};
$("latestMonth").onclick=()=>{const latest=inScope()[0];if(latest){$("year").value="";periodOptions();$("from").value="";$("to").value="";$("month").value=latest.D.slice(0,6);draw();}};
for(const id of ["version","year","month","from","to"])$(id).onchange=draw;
for(const id of ["rowStatus","rankFilter"])$(id).onchange=()=>{pg=1;drawEvidence();};
$("query").oninput=()=>{pg=1;drawEvidence();};
$("previous").onclick=()=>{pg--;drawEvidence();};$("next").onclick=()=>{pg++;drawEvidence();};$("exportJson").onclick=exportData;init();void trainingCoverage();
})();
