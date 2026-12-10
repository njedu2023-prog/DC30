"use strict";
(async()=>{
 const {$,el,date,pct,cell,msg,read,opts,set} = DC30View;
 const {cards,meter,box}=DC30Stats;
 const day=$("signalDay"),button=$("expandRanks"),body=$("statsBody");
 let expanded=false,all=[],byDay=new Map();
 const rate=(h,k)=>k?pct(h/k):"待核验";
 function render(){
  const d=byDay.get(day.value);
  const rows=d?d.observations.map(o=>({rank:o.promotion_rank,signals:1,known:Number(typeof o.promoted==="boolean"),promoted:Number(o.promoted===true),code:o.code})).sort((a,b)=>a.rank-b.rank):all;
  const sum=(rs,key)=>rs.reduce((a,r)=>a+r[key],0);
  const top=rows.filter(r=>r.rank<=10),kt=sum(top,"known"),ht=sum(top,"promoted"),k=sum(rows,"known"),h=sum(rows,"promoted"),signals=sum(rows,"signals");
  const hint=(hits,known)=>hits+" 封板 / "+known+" 已核实";
  cards([["晋级前十 · 晋级率",rate(ht,kt),hint(ht,kt)],["全池晋级率",rate(h,k),hint(h,k)],["已核实席位",String(k),"共入选 "+signals+" 席次"],["待核验席位",String(signals-k),"暂不计入晋级率"]]);
  const nd=byDay.size;set("scopeText",d?"T 日收盘核验 · "+date(d.T):"累计"+(nd?" · "+nd+" 个信号日":""));
  const shown=expanded?rows:top;const frag=document.createDocumentFragment();
  for(const r of shown){const tr=el("tr"),rk=cell(tr,"晋"+r.rank);
   if(r.code)rk.append(box("small","subLine",r.code));
   cell(tr,r.signals);cell(tr,r.known);cell(tr,r.promoted);
   const v=cell(tr);if(r.known)v.append(meter(r.promoted/r.known));v.append(rate(r.promoted,r.known));frag.append(tr);}
  body.replaceChildren(frag);
  set("visibleCount","显示 "+shown.length+" / "+rows.length+" 个名次");
  button.hidden=rows.length===top.length;button.setAttribute("aria-expanded",String(expanded));button.textContent=expanded?"收起至前十 ▴":"展开全部 "+rows.length+" 个名次 ▾";
  msg("statsNote",!rows.length?"该范围暂无晋级席位。":!k?"尚无可核验的 T 日收盘结果。":"");
 }
 try{
  const {data}=await read("promotion.json");
  if(!Array.isArray(data?.by_rank)||data.by_rank.some(r=>!r||!Number.isInteger(r.rank)||r.rank<1||!["signals","known","promoted"].every(key=>Number.isInteger(r[key])&&r[key]>=0)||r.promoted>r.known||r.known>r.signals)||new Set(data.by_rank.map(r=>r.rank)).size!==data.by_rank.length)throw Error();
  all=data.by_rank.slice().sort((a,b)=>a.rank-b.rank);
  for(const d of data.daily||[]){if(/^\d{8}$/.test(d.D)&&Array.isArray(d.observations)&&d.observations.every(o=>Number.isInteger(o.promotion_rank)&&o.promotion_rank>0&&[true,false,null].includes(o.promoted)))byDay.set(d.D,d);}
  opts(day,[["","全部信号日"],...[...byDay.keys()].sort().reverse().map(d=>[d,date(d)])],"");
  day.onchange=()=>{expanded=false;render();};button.onclick=()=>{expanded=!expanded;render();};
  set("statsDate","截至 "+date(data.as_of));render();
 }catch{body.replaceChildren();msg("statsNote","晋级统计暂不可用。");set("statsDate","待核验");day.disabled=true;}
})();
