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

const original057="+0.57/20261211";
const rank4="dc30-firstboard-rank4-residual-1301-v2-20261207";
const baseModel="dc30-firstboard-hgb-platt-ridge-1301-v1-20261201";
function modelName(version){
  return version===original057?"原版 057":version===rank4?"盈4修正版":version===baseModel?"基础双榜":version||"版本待核验";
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
return {$,el,set,visible,datere,date,num,fixed,pct,direction,cell,msg,opts,order,read,markDualTopTen,modelName,original057,rank4,baseModel};
})());
