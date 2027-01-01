/* Read-only view of the frozen weights, verified lists and per-version outcome summaries. */
"use strict";
(async()=>{
 const {$,el,cell,set,read,date,datere,pct,num,msg}=window.DC30View;
 const {baseModel:base,rank4:v2,mx04s,mx04sManifest,mx04sFacts,sd01,sd01Manifest,sd01Facts,original057,modelName}=window.DC30View;
 const catalogue=new Map([
  [base,["V1 · 基础双榜","2026-12-06 19:00:58","af56bf39c782eba0e02671bff8ef86fabdf086d6"]],
  [v2,["V2 · 盈4修正","2026-12-06 23:00:23","ca273d45272927d0651d001f9c2c367b56bde048"]]
 ]);
 const short=v=>catalogue.get(v)?.[0]||modelName(v), fmt=v=>num(v)?pct(v,true):"样本不足", fraction=(x,n)=>num(x)&&num(n)&&n>0?pct(x/n):"待核验";
 const link=(url,label)=>{const a=el("a",label);a.href=url;return a;};
 function row(id,values){const tr=el("tr");for(const v of values)cell(tr,v);$(id).append(tr);return tr;}
 const nav=document.querySelector(".workspace"),active=nav.querySelector('[aria-current="page"]');
 if(active&&nav.scrollWidth>nav.clientWidth)nav.scrollLeft=active.offsetLeft-nav.offsetLeft-(nav.clientWidth-active.offsetWidth)/2;
 const d=new URL(location.href).searchParams.get("d");
 async function source(){
  if(d&&!datere.test(d)){set("selected","名单日期无效");set("selectedDate","名单日期无效");return;}
  try{
   const {data:x,base:url}=await read(d?"days/"+d+".json":"latest.json");
   if(!datere.test(x.D)||(d&&d!==x.D))throw Error();
   set("selectedDate","所选名单 D "+date(x.D));
   set("selected","D "+date(x.D)+" · "+(x.model_version||"版本待核验")+" · 名单数据截至 "+(x.as_of||"待核验"));
   if($("riskLink"))$("riskLink").href="./risk.html?d="+x.D;$("back").href="./index.html?d="+x.D;
   if([sd01,mx04s].includes(x.model_version)&&Number.isInteger(x.sd01_minute_count)&&x.rows?.length){
    $("selected").append(" · D 日分钟完整 "+x.sd01_minute_count+" / "+x.rows.length+" 只");
   }
   const links=$("sources");links.append(link(url,"冻结名单"));
   if(["READY","BACKTEST","EMPTY"].includes(x.status))links.append(link("./data/exits/"+x.D+".json","到期收益明细"));
   if(/^[a-f0-9]{40}$/.test(x.upstream_sha))links.append(link("https://github.com/njedu2023-prog/a-share-top3-data/tree/"+x.upstream_sha,"上游 "+x.upstream_sha.slice(0,9)));
  }catch{set("selected","本期名单来源待核验");}
 }
 void source();
 try{
  const {data:x}=await read("model-profile.json");
  if(x.schema!=="dc30.model-profile.v1"||!datere.test(x.as_of)||!Array.isArray(x.evidence))throw Error();
  const m=x.model, a=m.official_profit_release, r4=m.rank4_release||(a?.id===v2?a:null), next=m.original_057_release, f=x.promotion_fit, ev=x.evidence;
  const deployed=m.deployed_profit_release||m.mx04s_release||m.sd01_release||a;
  const activeId=deployed?.id||m.id, filled=activeId===original057, isSD01=activeId===sd01, isMX=activeId===mx04s;
  const current=ev.find(z=>z.version===activeId&&z.scope==="forward");
  if(deployed&&m.id!==activeId){
   set("scheduledRelease","自 D 日 "+date(deployed.effective_from)+" 起使用 "+short(activeId)+"。最近冻结名单使用 "+short(m.id)+"。");$("scheduledRelease").hidden=false;
  }
  set("asof","统计截至 "+date(x.as_of));
  set("release","当前出榜 · "+short(activeId));
  set("profitFit",isMX?"MX04-S · 三席分工与全池排序":isSD01?"SD01 · 三段预计收益合计扣费":filled?"岭回归 · 买入后预计净收益":activeId===v2?"岭回归 · 盈4修正":"岭回归 · 全池评分");
  function facts(id,items){for(const [k,v] of items){const pair=el("div");pair.append(el("dt",k),el("dd",v));$(id).append(pair);}}
  const whole=n=>num(n)?n.toLocaleString("zh-CN"):"待核验";
  if(isMX)facts("profitFacts",mx04sFacts(deployed));
  else if(isSD01)facts("profitFacts",sd01Facts(m.sd01_release||deployed));
  else facts("profitFacts",[
   ["模型输入",m.features.length+" 项，含量价、缺值标志、池大小、晋级概率及其分位"],
   [filled?"057 训练":"基础训练",whole(m.profit_training_days)+" 个信号日 · "+whole(m.profit_training_rows)+(filled?" 笔已退出交易":" 个席位")],
   filled?["训练目标","买入后按 "+m.exit_clock+" 模拟退出的扣费净收益"]:["席位构成",whole(m.verified_sells)+" 个已平仓 · "+whole(m.verified_no_fills)+" 个确认未买"],
   ["标签截止",date(m.training_end)],["岭回归参数","正则化系数 "+m.ridge_alpha]]);
  if(a?.id===v2&&activeId===v2)facts("profitFacts",[["盈4样本",whole(a.training_rows)+" 个历史盈4样本，标签截至 "+date(a.training_end)],
   ["分数修正","自 "+date(a.effective_from)+" 起，全池每只股票的基础分加上预计误差的 "+pct(a.weight)],
   ["修正层数据",a.training_origin]]);
  facts("promoFacts",[
   ["模型结构","直方图梯度提升 · "+m.promotion_features.length+" 项输入 · "+m.promotion_trees+" 棵树"],
   ["拟合样本",whole(f.train_dates)+" 个信号日 · "+whole(m.promotion_fit_rows)+" 条"],
   ["拟合标签截止",date(f.fit_max_label)],["概率校准","Platt · "+whole(f.calibration_dates)+" 个信号日 · "+whole(m.promotion_calibration_rows)+" 条"],
   ["校准区间","首个信号日 "+date(f.calibration_first_signal)+"，标签截至 "+date(f.calibration_max_label)],
   ["用于盈利训练",isMX?"MX04-S 保留全池排名，晋级榜独立展示。":isSD01?"SD01 独立对全池打分":"使用逐月向前预测的晋级概率"]]);
  const metric=(id,text,val)=>{set(id,text);if(num(val)&&val!==0)$(id).classList.add(val>0?"up":"down");};
  function major(id,value,empty,sign=false){
   metric(id,num(value)?pct(value,sign):empty,sign?value:null);
   $(id).classList.toggle("pending",!num(value));
  }
  if(current){
   const z=current;major("profitValue",z.mean,"待核验",true);
   set("profitNote","已核验 "+whole(z.known)+" / "+whole(z.top)+" 个前十席位");
   metric("spread",num(z.spread)?pct(z.spread,true):"—",z.spread);set("winRate",num(z.win_rate)?pct(z.win_rate):"—");
   major("promoValue",num(z.promo10_hits)&&z.promo10_known>0?z.promo10_hits/z.promo10_known:null,"待核验");
   set("promoNote","前十已核验 "+whole(z.promo10_known)+" 个席位，其中 "+whole(z.promo10_hits)+" 个封二板");
   set("poolRate",z.promo_known?fraction(z.promo_hits,z.promo_known):"—");set("brier",num(z.brier)?z.brier.toFixed(4):"—");
  }else{for(const id of ["profitValue","promoValue"])major(id,null,"暂无样本");
   for(const id of ["profitNote","promoNote"])set(id,"当前版本尚无正式前瞻记录");}
  const sorted=ev.slice().sort((a,b)=>(b.scope==="forward")-(a.scope==="forward")||b.last.localeCompare(a.last));
  for(const z of sorted){
   const title=short(z.version)+" · "+(z.scope==="forward"?"正式前瞻":"历史回放");
   row("profitMetrics",[title,z.days,z.known+" / "+z.top,z.settled+" / "+z.cash,fmt(z.mean),num(z.win_rate)?pct(z.win_rate):"样本不足",fmt(z.spread),z.paired_days]);
   if(z.scope==="forward")row("promotionMetrics",[short(z.version),z.promo10_hits+" / "+z.promo10_known,fraction(z.promo10_hits,z.promo10_known),z.promo_hits+" / "+z.promo_known,fraction(z.promo_hits,z.promo_known),num(z.brier)?z.brier.toFixed(4):"待核验"]);
  }
  for(const id of [...new Set([activeId,m.sd01_release?.id,next?.id,m.id,...sorted.map(z=>z.version),r4?.id,m.base_id].filter(Boolean))]){
   const rec=catalogue.get(id), z=ev.find(z=>z.version===id&&z.scope==="forward");
   const when=id===activeId&&deployed?deployed.effective_from:id===sd01?(m.sd01_release?.effective_from||z?.first):id===next?.id?z?.first:id===r4?.id?r4.effective_from:id===m.base_id?(m.base_effective_from||m.effective_from):null;
   const state=id===activeId?"当前出榜模型"+(z?"":" · 待首份正式名单"):id===next?.id&&!z?"前瞻对照":id===m.id?"最近名单使用":"历史版本";
   const tr=row("versions",[short(id),"",when?date(when):id===original057?"未启用":"未记录",z?(z.first===z.last?date(z.first):date(z.first)+" 至 "+date(z.last))+"（"+z.days+" 份）":"本统计期无正式名单",state]);
   const sub=el("span",id);sub.className="versionId";tr.cells[0].append(sub);
   if(id===activeId)tr.className="activeModel";
   if(id===mx04s)tr.cells[1].append(link(mx04sManifest,"MX04-S 冻结清单"));else if(id===sd01)tr.cells[1].append(link(sd01Manifest,"SD01 冻结清单"));else if(rec)tr.cells[1].append(link("https://github.com/njedu2023-prog/DC30/commit/"+rec[2],rec[1]));else if(id===next?.id)tr.cells[1].append(link("https://github.com/njedu2023-prog/DC30/blob/main/cascade/artifacts/original-057.json","057 冻结权重"));else tr.cells[1].textContent="未记录";
  }
 }catch{set("asof","数据暂不可用");set("profitNote","未取得可核验的模型档案");set("promoNote","未取得可核验的模型档案");msg("transport","模型档案暂时无法读取，请稍后刷新，或查看页面下方的权重与指标数据。");}
})();
