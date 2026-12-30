/* Shared formatting and read-only data transport for the DC30 public site. */
"use strict";
window.DC30View=Object.freeze((()=>{
const $=id=>document.getElementById(id), el=(tag,text)=>{const n=document.createElement(tag); if(text!=null)n.textContent=text;return n;};
const set=(id,t)=>{$(id).textContent=t;}, visible=(id,b)=>{$(id).hidden=!b;};
const datere=/^\d{8}$/, date=s=>datere.test(s)?s.slice(0,4)+"-"+s.slice(4,6)+"-"+s.slice(6):"待核实";
const num=x=>typeof x==="number"&&Number.isFinite(x), fixed=x=>num(x)?x.toLocaleString("zh-CN",{minimumFractionDigits:2,maximumFractionDigits:2}):"待核实";
const pct=(x,sign=false)=>num(x)?(sign&&x>0?"+":"")+(100*x).toFixed(2)+"%":"待核实";
const direction=(cell,x)=>{if(num(x)&&x!==0)cell.className=x>0?"up":"down";};
const cell=(tr,t)=>tr.appendChild(el("td",t)), msg=(id,t)=>{set(id,t||"");visible(id,!!t);};
const opts=(select,values,value)=>{select.replaceChildren(...values.map(([v,text])=>new Option(text,v))); select.value=value;};
const order=(a,b)=>String(a).localeCompare(String(b));
const RAW="https://raw.githubusercontent.com/njedu2023-prog/DC30/main/docs/data/";
const live=location.hostname==="njedu2023-prog.github.io"&&/^\/DC30(?:\/|$)/.test(location.pathname);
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
    catch{base=fallback.href;msg("transport","主分支数据暂不可取，以下部分内容使用站内发布快照。请核对各区域显示的日期。");}
  }
  if(!res)res=await remote(fallback);
  // Invalid JSON or a malformed remote schema is never replaced with a silently older ranking.
  const data=await res.json();return {data,base};
}

const mx04s="MX04-S",mx04sStart="20261230";
const mx04sManifest="https://github.com/njedu2023-prog/DC30/blob/main/cascade/artifacts/mx04s/manifest.json";
const mx04sBasis="参考分来自 MX02-C 或 SD01，未计入席位分工。请按冻结名次查看，分数不代表最终预计收益，名次不构成交易指令。";
function mx04sDetail(r){
  return [r.mx04s_role,"MX02-C 第 "+(r.mx04s_c_rank??"—")+" 名","参考分来源 "+(r.mx04s_score_source||"待核验"),
    "SD01 对照第 "+(r.sd01_profit_rank??"—")+" 名 · "+pct(r.sd01_profit_score,true)].filter(Boolean).join(" · ");
}
function mx04sFacts(r){
  return [
    ["生效信号日",date(r.effective_from)],
    ["全池排名",r.formula||"待核验"],
    ["分数口径",mx04sBasis],
    ["模拟退出","T+1 "+r.clock+" 发出指令，核验结束于 "+r.bar_end+" 的分钟线，往返成本 "+pct(r.round_trip_cost)+"。"],
    ["训练标签截止",date(r.training_last_possible_label)],
    ["训练样本",num(r.training_days)&&num(r.training_rows)?r.training_days+" 个信号日 · "+r.training_rows.toLocaleString("zh-CN")+" 条":"待核验"],
    ["训练来源",r.training_source||"待核验"],
    ["每日上游",r.daily_source||"待核验"]
  ];
}
const sd01="SD01";
const sd01Manifest="https://github.com/njedu2023-prog/DC30/blob/main/cascade/artifacts/sd01/manifest.json";
function sd01Legs(r){
  const parts=[r.sd01_t,r.sd01_night,r.sd01_morning];
  if(!parts.every(num))return "三段预测明细待核验";
  return "预计 T 买入至收盘 "+pct(parts[0],true)+" · 隔夜 "+pct(parts[1],true)+" · 次日开盘至 10:19 "+pct(parts[2],true)+" · 往返扣费 0.45%"+(r.sd01_minute_available===false?" · D 日分钟输入缺失":"");
}
function sd01Facts(r){
  const count=n=>Number.isInteger(n)?n.toLocaleString("zh-CN")+" 笔":"待核验";
  return [
    ["生效信号日",date(r.effective_from)],
    ["全池打分","以模拟买入本金为基准，三段预计收益相加后扣除 0.45% 往返成本。"],
    ["模型输入",(r.feature_count??"待核验")+" 项。D 日分钟数据不全时按模型规则保留缺值。"],
    ["T 竞价至收盘",count(r.training_rows?.t)],
    ["收盘至次日开盘",count(r.training_rows?.night)],
    ["开盘至 "+(r.clock||"计划退出"),count(r.training_rows?.morning)],
    ["训练标签截止",date(r.training_last_possible_label)],
    ["训练信号日",Number.isInteger(r.training_days)?r.training_days+" 日":"待核验"],
    ["训练来源",r.training_source||"待核验"]
  ];
}
const original057="+0.57/20261211";
const rank4="dc30-firstboard-rank4-residual-1301-v2-20261207";
const baseModel="dc30-firstboard-hgb-platt-ridge-1301-v1-20261201";
function modelName(version){
  return version===mx04s?"MX04-S 三席分工模型":version===sd01?"SD01 三段收益模型":version===original057?"原版 057":version===rank4?"盈4修正版":version===baseModel?"基础双榜":version||"版本待核验";
}
function markDualTopTen(host,profit,promotion){
  if([profit,promotion].every(n=>Number.isInteger(n)&&n>=1&&n<=10)){
    const badge=el("span","🔥");
    badge.className="dualTopTen";badge.title="盈利、晋级均为当日前十";
    badge.setAttribute("role","img");badge.setAttribute("aria-label",badge.title);
    host.append(" ",badge);
  }
  return host;
}
return {$,el,set,visible,datere,date,num,fixed,pct,direction,cell,msg,opts,order,read,markDualTopTen,modelName,mx04s,mx04sStart,mx04sManifest,mx04sBasis,mx04sDetail,mx04sFacts,sd01,sd01Manifest,sd01Legs,sd01Facts,original057,rank4,baseModel};
})());
