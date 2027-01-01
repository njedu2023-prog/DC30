/* Read-only risk browser. Load only one day and never guess missing predictions. */
"use strict";
(()=>{
const {$,el,set,msg,visible,opts,date,datere,num,pct,fixed,cell,direction,read,modelName}=window.DC30View;
const keys=["R1","R2","R3","R4","R5","X3-1","X3-2","X3-3"];
const kinds={active:"研究",candidate:"候选",base:"对照"};
const validDate=v=>typeof v==="string"&&datere.test(v);
const compatible=x=>x?.system==="DC30"&&x.version==="FB-risk-v1";
const validInt=n=>Number.isInteger(n)&&n>=0;
const format=x=>num(x)?pct(x,true):"待核";
const rate=x=>num(x)?pct(x):"—";
const money=x=>num(x)?fixed(x/100)+" 元":"—";
const span=(name,text)=>{const s=el("span",text);s.className=name;return s;};
const appendPair=(dl,name,value)=>{const div=el("div");div.append(el("dt",name),el("dd",value));dl.append(div);};
let index,audit,board,day,request=0,baseURL;
function checkIndex(x){
  if(!compatible(x)||x.schema!==1||x.simulation_only!==true||x.actual_execution_claimed!==false||
     x.upstream!=="njedu2023-prog/a-share-top3-data"||x.policy!==audit.policy||x.asof!==audit.asof||
     !validDate(x.asof)||!Array.isArray(x.days)||x.days[0]?.d!==x.asof||
     !x.days.every((a,i)=>validDate(a.d)&&a.d<=x.asof&&(!i||x.days[i-1].d>a.d)&&validInt(a.n)&&
       /^[a-f0-9]{64}$/.test(a.sha256)&&typeof a.frozen==="boolean"&&a.sha256===audit.files["days/"+a.d+".json"])||
     !keys.every(k=>{
       const q=x.tasks?.[k];
       return q?.title&&q.definition&&q.minimum&&q.validation&&validInt(q.ready)&&validInt(q.days);
     }))throw Error("风险研究摘要待核验");
}
async function verified(path,sha){
  const response=await fetch(new URL(path,baseURL),{cache:"no-store",signal:AbortSignal.timeout(12000)});
  if(!response.ok)throw Error("风险记录暂不可读");
  const bytes=await response.arrayBuffer();
  const hash=new Uint8Array(await crypto.subtle.digest("SHA-256",bytes));
  if(Array.from(hash,b=>b.toString(16).padStart(2,"0")).join("")!==sha)throw Error("摘要不符");
  return JSON.parse(new TextDecoder().decode(bytes));
}
async function verifiedDay(item){
  const x=await verified("days/"+item.d+".json",item.sha256);
  if(!compatible(x)||x.schema!==1||x.policy!==index.policy||x.d!==item.d||x.frozen!==item.frozen||!Array.isArray(x.rows)||x.rows.length!==item.n||
     !validDate(x.t)||!validDate(x.u)||!(x.d<x.t&&x.t<x.u))throw Error("日期或版本不符");
  return x;
}
function checkBoard(x,b){
  if(!b||!["READY","EMPTY"].includes(b.status)||b.upstream_repository!=="njedu2023-prog/a-share-top3-data"||
     b.D!==x.d||b.T!==x.t||b.U!==x.u||b.model_version!==x.model||b.pool_size!==x.rows.length||
     (b.status==="EMPTY")!==(x.rows.length===0)||b.rows?.length!==x.rows.length)throw Error("双榜日期或数量不符");
  const map=new Map(b.rows.map(r=>[r.code,r])),ranks=new Set(),promotions=new Set();
  for(const r of x.rows){
    const m=map.get(r.code);
    if(!m||m.name!==r.name||m.profit_rank!==r.rank||m.promotion_rank!==r.promotion||
       !Array.isArray(r.tags)||!keys.slice(0,5).every(k=>r.tasks[k]))throw Error("股票或名次不符");
    map.delete(r.code);ranks.add(r.rank);promotions.add(r.promotion);
    for(const [k,t] of Object.entries(r.tasks)){
      if(!keys.includes(k)||!t||![0,1,null].includes(t.y)||![true,false,null].includes(t.base)||
         (k.startsWith("X3")&&(x.model!=="MX04-S"||k!=="X3-"+r.rank))||
         (!x.frozen&&(t.base!==null||t.active||t.candidate))||
         ![t.active,t.candidate].every(p=>p===null||(num(p?.score)&&typeof p.alert==="boolean")))throw Error("提示记录不符");
    }
  }
  for(let i=1;i<=x.rows.length;i++)if(!ranks.has(i)||!promotions.has(i))throw Error("名次不连续");
}
function comparison(detail,title,q){
  if(!q)return;
  detail.append(el("h3",title));
  if(!q.rows){detail.append(el("p","暂无可核验记录。"));return;}
  const dl=el("dl");
  for(const [name,value] of [["信号日 / 股次",q.days+" / "+q.rows],["命中 / 提示",q.hits+" / "+q.alerts],
    ["提示命中率",rate(q.precision)],["同期发生率",rate(q.prevalence)],["召回率",rate(q.recall)],
    ["漏报 / 误报",q.missed+" / "+q.false_alarms]])appendPair(dl,name,value);
  if(num(q.skip_fen))appendPair(dl,"模拟跳过净改善",money(q.skip_fen));
  detail.append(dl);
  if(num(q.precision)&&q.precision<q.prevalence)detail.append(el("p","提示后的事件发生率低于同期样本，尚不能据此规避风险。"));
}
function renderChecks(){
  set("sealed",index.latest_frozen?"最近冻结 "+date(index.latest_frozen):"尚无当晚冻结的风险预测");
  for(const k of keys){
    const s=index.tasks[k],m=s.minimum,v=s.validation;
    if(k[0]==="R")$("definitions").append(el("p",k+" · "+s.definition));
    const panel=el("details"),summary=el("summary"),heading=el("div");
    heading.append(span("key",k),el("strong",s.title));
    const phase={collecting:"积累样本",challenger:"候选验证",active:"研究跟踪",paused:"暂停训练"}[s.stage]||"待核";
    summary.append(heading,span("phase",phase));
    for(const [label,n,target] of [["已成熟",s.ready,m.rows],["信号日",s.days,m.days],["验证日",v.days,v.minimum_days],["已核提示",v.alerts,v.minimum_alerts]]){
      const div=el("div"),progress=el("progress");
      progress.max=target;progress.value=Math.min(n,target);progress.setAttribute("aria-label",label);
      div.append(el("small",label),el("b",n+" / "+target),progress);summary.append(div);
    }
    const detail=el("div"),training=el("dl"),checks=el("dl");
    detail.className="explain";
    const current=s.challenger?"候选版本":s.active?"研究版本":"待试训";
    detail.append(el("p",s.definition),el("h3","训练样本 · "+s.reason));
    for(const [name,value] of [["事件发生 / 门槛",s.positive+" / "+m.positive],["未发生 / 门槛",s.negative+" / "+m.negative],
      ["待核结果",s.pending],["确认未买排除",s.excluded??0],["输入不可用",s.missing],["全记录",s.rows]])appendPair(training,name,value);
    detail.append(training);
    if(s.eligible)detail.append(el("p","截至 "+date(index.asof)+"，已有 "+s.ready+" 笔成熟样本。其中 "+s.eligible.ready+" 笔在该日之前可知，可用于当日试训。"));
    detail.append(el("h3","后续独立验证 · "+current+(v.passed?" · 达到研究门槛":"")));
    const target=k.startsWith("X3")?"提示中净亏占比至少 80%":k==="R3"?"提示中净亏占比至少 65%":"平衡准确率提高至少 2.5 个百分点";
    if(v.minimum_alert_days)detail.append(el("p","准入目标包括"+target+"，提示覆盖至少 "+v.minimum_alert_days+" 个信号日。"));
    if(!v.rows)detail.append(el("p","暂无可核验的前向样本，命中率与召回率待验证。"));
    else{
      for(const [name,value] of [["已核股次",v.rows],["提示命中",v.hits+" / "+v.alerts],["提示命中率",rate(v.precision)],["同期发生率",rate(v.prevalence)],
        ["召回率",rate(v.recall)],["漏报 / 误报",v.missed+" / "+v.false_alarms]])appendPair(checks,name,value);
      if(validInt(v.alert_days))appendPair(checks,"有提示的信号日",v.alert_days);
      if(num(v.base_precision))appendPair(checks,"对照命中率",rate(v.base_precision));
      if(num(v.base_recall))appendPair(checks,"对照召回率",rate(v.base_recall));
      if(num(v.precision_low)&&num(v.precision_high))appendPair(checks,"命中率 95% 区间",rate(v.precision_low)+"–"+rate(v.precision_high));
      if(num(v.balanced_gain))appendPair(checks,"平衡准确率增量",(100*v.balanced_gain).toFixed(2)+" 个百分点");
      if(num(v.skip_fen)){
        appendPair(checks,"模拟跳过净改善",money(v.skip_fen));
        appendPair(checks,"相对对照增量",money(v.delta_fen));
      }
      for(const [suffix,label] of [["day","日"],["stock","股"],["month","月"]]){
        const gain=v["without_top_"+suffix];
        if(num(gain))appendPair(checks,"去最大贡献"+label+"后增量",num(v.delta_fen)?money(gain):(100*gain).toFixed(2)+" 个百分点");
      }
      detail.append(checks,el("p","提示命中率按有结果的提示计算，召回率按实际发生的事件计算。区间按笔估算，同日相关性可能令区间偏窄。模拟跳过后不补买。"));
    }
    if(s.active&&s.challenger&&s.active_validation){
      const a=s.active_validation;
      detail.append(el("p","研究版本另计 "+a.days+" 日、"+a.rows+" 笔，提示命中 "+a.hits+" / "+a.alerts+"，漏报 "+a.missed+" 笔。"));
    }
    comparison(detail,"简易对照 · 当晚冻结后的前向核验",s.comparison);
    comparison(detail,"简易对照 · 历史复算至 2026-12-31",s.historical);
    if(s.active)detail.append(el("small","研究版本 "+s.active));
    if(s.challenger)detail.append(el("small","候选版本 "+s.challenger));
    panel.append(summary,detail);$("checks").append(panel);
  }
  opts($("event"),[["","所有事件"],...keys.map(k=>[k,k+" "+index.tasks[k].title])],"");
}
function applicable(r,k){return k==="R1"||r.filled!==false;}
function marked(t,mode){return mode==="base"?t.base===true:t[mode]?.alert===true;}
function selected(r){
  const q=$("search").value.trim().toUpperCase(),key=$("event").value,mode=$("mode").value;
  if(q&&!(r.name+" "+r.code).toUpperCase().includes(q))return false;
  return Object.entries(r.tasks).some(([k,t])=>
    (!key||key===k)&&(mode==="all"|| (mode==="pending"?applicable(r,k)&&t.y===null:
      mode==="occurred"?t.y===1:marked(t,mode))));
}
function predictions(r){
  const td=el("td");td.className="forecast";
  const entries=Object.entries(r.tasks);
  for(const [type,title] of Object.entries(kinds)){
    const labels=entries.filter(([,t])=>marked(t,type)).map(([k])=>k);
    if(labels.length)td.append(span(type,title+" "+labels.join(" · ")));
  }
  if(!td.children.length)td.textContent=entries.some(([,t])=>t.base!==null||t.active||t.candidate)?"未触发":"缺输入";
  return td;
}
function stockDetails(r){
  const box=el("div"),table=el("table"),head=el("tr"),body=el("tbody");
  box.className="breakdown";
  for(const label of ["风险事件","简易对照","研究版","候选版","核验"])head.append(el("th",label));
  table.createTHead().append(head);
  for(const k of keys){
    const t=r.tasks[k];
    if(!t)continue;
    const tr=el("tr");
    cell(tr,k+" "+index.tasks[k].title);
    cell(tr,t.base===null?"—":t.base?"提示":"未触发");
    for(const p of [t.active,t.candidate]){
      const td=cell(tr,p?(p.alert?"提示":"未触发"):"—");
      if(p)td.append(el("small",p.score.toFixed(3)));
      if(p?.alert)td.className="occurred";
    }
    const td=cell(tr,!applicable(r,k)?"不适用":t.y===null?"待核":t.y?"发生":"未发生");
    if(t.y===1)td.className="occurred";
    body.append(tr);
  }
  table.append(body);
  box.append(el("p",r.name+" · "+r.code+"　"+r.tags.join(" · ")),table);
  if(r.filled!==false)box.append(el("p","买后日内 "+format(r.intraday)+" · 收盘至退出 "+format(r.overnight)+" · 扣费收益 "+format(r.net_return)+
     (num(r.qty)?" · "+r.qty+" 股":"")+(validDate(r.sell_date)?" · 模拟退出 "+date(r.sell_date)+" "+(r.sell_time||""):"")+(num(r.net_fen)?" · 净额 "+money(r.net_fen):"")));
  box.append(el("small",day.frozen?"— 表示该项未生成。模型分数不代表概率。":"当晚未冻结风险预测，只展示已核模拟结果。"));
  return box;
}
function draw(){
  if(!day)return;
  const rows=day.rows.filter(selected),body=$("stocks");
  body.replaceChildren();
  set("total",rows.length+" / "+day.rows.length+" 只");
  const noSeal=!day.frozen&&Object.hasOwn(kinds,$("mode").value);
  msg("empty",!day.rows.length?"当日已确认无合格首板。":noSeal?"当晚未冻结风险预测，无法按提示筛选。":!rows.length?"没有符合当前筛选条件的股票。":"");
  visible("list",rows.length>0);
  for(const r of rows){
    const tr=el("tr"),button=el("button"),name=cell(tr);
    const ticker=span("ticker");
    ticker.append(span("code",r.code.slice(0,6)),span("place","盈"+r.rank+" / 晋"+r.promotion));
    button.append(el("b",r.name),ticker);
    button.setAttribute("aria-expanded","false");name.append(button);
    const tags=cell(tr);
    r.tags.forEach(x=>tags.append(span("tag",x)));
    tr.append(predictions(r));
    const fill=r.filled===true?"已买":r.filled===false?"未买":"待核";
    cell(tr,fill).className="outcome";
    for(const [value,k] of [[r.intraday,"R2"],[r.overnight,"R4"],[r.net_return,"R5"]]){
      const td=cell(tr,r.filled===false?"—":format(value));
      direction(td,value);td.classList.add("outcome");
      if(r.tasks[k].y===1)td.append(span("flag",k==="R5"?"重亏":k));
    }
    const brief=cell(tr,r.filled===false?"未买":num(r.net_return)?format(r.net_return):r.filled?"已买 · 待核":"待核");
    direction(brief,r.net_return);brief.classList.add("brief");
    if(r.tasks.R5.y===1)brief.append(span("flag","重亏"));
    const detail=el("tr");
    tr.onclick=()=>{
      const open=!detail.isConnected;
      button.setAttribute("aria-expanded",String(open));tr.classList.toggle("open",open);
      if(open){
        const td=cell(detail);td.colSpan=8;td.append(stockDetails(r));tr.after(detail);
      }else detail.remove();
    };
    body.append(tr);
  }
}
function renderDay(){
  const all=day.rows,settled=all.filter(r=>num(r.net_return));
  day.rows.sort((a,b)=>a.rank-b.rank);
  set("dates","T 竞价 "+date(day.t)+"　 T+1 计划退出 "+date(day.u));
  set("title",all.length+" 只首板 · "+(day.frozen?"风险记录已冻结":"未冻结风险预测"));
  set("basis",modelName(day.model)+" · "+(day.origin==="pinned_reconstruction"?"D 日特征为历史重建":"D 日特征随榜冻结")+
    (day.frozen?"":" · 历史不补签"));
  $("counts").replaceChildren();
  appendPair($("counts"),"确认未买",all.some(r=>r.filled!==null)?all.filter(r=>r.filled===false).length:"待核");
  appendPair($("counts"),"已结算",all.some(r=>r.filled!==null)?settled.length:"待核");
  const nets=settled.filter(r=>r.tasks.R3.y!==null);
  appendPair($("counts"),"净亏 / 可核",nets.length?nets.filter(r=>r.tasks.R3.y===1).length+" / "+nets.length:"—");
  appendPair($("counts"),"其中重亏",settled.length?settled.filter(r=>r.tasks.R5.y===1).length:"—");
  $("list").classList.toggle("unsigned",!day.frozen);
  $("list").classList.toggle("waiting",!!all.length&&all.every(r=>r.filled===null));
  if($("list").classList.contains("waiting"))set("basis",$("basis").textContent+" · 竞价结果待核");
  draw();visible("result",true);
}
function route(d,validation){
  const url=new URL(location.href);
  if(d)url.searchParams.set("d",d);else url.searchParams.delete("d");
  if(validation)url.searchParams.set("view","validation");else url.searchParams.delete("view");
  history.pushState(null,"",url);show();
}
async function show(){
  const seq=++request,url=new URL(location.href),verify=url.searchParams.get("view")==="validation";
  const current=index.days[0]?.d,chosen=url.searchParams.get("d")||current;
  const i=index.days.findIndex(x=>x.d===chosen),item=index.days[i];
  visible("day",!verify);visible("validation",verify);
  $("daily").setAttribute("aria-pressed",String(!verify));$("verify").setAttribute("aria-pressed",String(verify));
  const query=validDate(chosen)?"?d="+chosen:"";
  $("back").href="./index.html"+query;$("rankLink").href=$("back").href+"#rankings";$("models").href="./models.html"+query;
  if(verify)return;
  day=null;visible("result",false);set("dates","");
  $("picker").value=chosen||"";$("picker").disabled=!current;
  $("prev").disabled=i<0||i===index.days.length-1;$("next").disabled=i<1;$("latest").disabled=!current;
  $("prev").onclick=()=>route(index.days[i+1].d);$("next").onclick=()=>route(index.days[i-1].d);
  if(!item){
    msg("loading",validDate(chosen)?date(chosen)+" 暂无已核风险记录，请选择已有日期。":"信号日待核验。");
    return;
  }
  msg("loading","正在核对 "+date(chosen)+" 双榜与风险摘要…");
  try{
    const [x,b]=await Promise.all([verifiedDay(item),board?.D===chosen?board:read("days/"+chosen+".json").then(r=>r.data)]);
    if(seq!==request)return;
    checkBoard(x,b);
    day=x;renderDay();msg("loading","");
  }catch{
    if(seq!==request)return;
    day=null;
    msg("loading",date(chosen)+" 风险记录与双榜或摘要未能核对，暂不显示。请稍后重试或浏览其他日期。");
  }
}
async function start(){
  const [risk,latest]=await Promise.allSettled([read("risk/audit.json"),read("latest.json")]);
  if(risk.status!=="fulfilled")throw Error();
  audit=risk.value.data;baseURL=risk.value.base;
  if(!compatible(audit)||audit.schema!==1||!/^[a-f0-9]{64}$/.test(audit.policy))throw Error();
  index=await verified("latest.json",audit.files["latest.json"]);checkIndex(index);
  board=latest.value?.data;
  const d=index.days[0]?.d;
  if(!validDate(board?.D))msg("sync","最新双榜待核验，以下仅供查阅研究归档。");
  else if(board.status==="DATA_PENDING")msg("sync",date(board.D)+" 双榜上游数据未齐。以下为按日期保存的研究归档。");
  else if(board.D!==d||board.D!==index.asof)msg("sync","双榜最新信号日 "+date(board.D)+" 与风险账本日期不一致，以下仅供查阅研究归档。");
  set("asof",index.version+" · 截至 "+date(index.asof));
  opts($("picker"),index.days.map(a=>[a.d,"D "+date(a.d)]),d);
  $("picker").onchange=e=>route(e.target.value);$("latest").onclick=()=>route("");
  $("verify").onclick=()=>route(new URL(location.href).searchParams.get("d"),true);
  $("daily").onclick=()=>route(new URL(location.href).searchParams.get("d"));
  $("event").onchange=draw;$("mode").onchange=draw;$("search").oninput=draw;
  $("reset").onclick=()=>{$("event").value="";$("mode").value="all";$("search").value="";draw();};
  renderChecks();addEventListener("popstate",show);show();
}
start().catch(()=>{
  set("asof","研究摘要待核");msg("loading","风险研究数据暂未通过核验，双榜可独立查看。");
  $("daily").disabled=$("verify").disabled=true;
});
})();
