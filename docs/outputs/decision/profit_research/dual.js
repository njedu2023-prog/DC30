// A frozen ranking may be replayed, but only today's verified settlement is used.
// The official research records never change, including when the filter is reset.
"use strict";
window.DC30Pair=(()=>{
 const {mx04s,sd01,mx04sStart}=window.DC30View;
 const requireMatch=(ok)=>{if(!ok)throw Error("双模型名册或版本不一致");};
 function replayDays(data,model,official){
  const release=model.mx04s_release;
  requireMatch(data.schema==="dc30.mx04s-replay.v1"&&data.mx04s_sha256===release.sha256&&
    data.sd01_sha256===model.sd01_release.sha256&&Array.isArray(data.days)&&data.days.length>0);
  const seen=new Set(),result=[];
  for(const d of data.days){
   const day=official.get(d.D);
   requireMatch(!seen.has(d.D)&&d.D<release.effective_from&&day?.model_version===sd01&&day.forward&&day.status==="READY"&&
     day.T===d.T&&day.U===d.U&&day.ranking_source_sha===d.ranking_source_sha&&day.rows.length===d.rows.length);
   seen.add(d.D);
   const byCode=new Map(d.rows.map(r=>[r.code,r]));
   const rows=day.rows.map(r=>{
    const a=byCode.get(r.code);
    requireMatch(a?.sd01_profit_rank===r.profit_rank&&Number.isFinite(a.sd01_profit_score)&&
       Math.abs(a.sd01_profit_score-r.profit_score)<1e-12&&Number.isFinite(a.profit_score)&&
       ["MX02-C","SD01"].includes(a.mx04s_score_source)&&
       a.mx04s_role===(day.rows.length>=3&&a.profit_rank<=3?release.roles[a.profit_rank-1]:null));
    // Only copy ranking fields from the replay. Exit status, dates and P&L stay with r.
    const {profit_rank,profit_score,mx04s_role,mx04s_c_rank,mx04s_score_source,sd01_profit_rank,sd01_profit_score}=a;
    return {...r,profit_rank,profit_score,mx04s_role,mx04s_c_rank,mx04s_score_source,sd01_profit_rank,sd01_profit_score};
   }).sort((a,b)=>a.profit_rank-b.profit_rank);
   requireMatch(rows.every((r,i)=>r.profit_rank===i+1));
   result.push({...day,model_version:mx04s,official_version:sd01,status:"BACKTEST",forward:false,ranking_origin:"replay",rows});
  }
  return result.sort((a,b)=>b.D.localeCompare(a.D));
 }
 function comparisonDays(days){
  return days.map(d=>{
   const rows=d.rows.map(r=>{
    const {mx04s_role,mx04s_score_source,mx04s_c_rank,sd01_profit_score,sd01_profit_rank,...v}=r;
    return {...v,profit_rank:sd01_profit_rank,profit_score:sd01_profit_score,mx04s_profit_rank:r.profit_rank};
   }).sort((a,b)=>a.profit_rank-b.profit_rank);
   requireMatch(rows.every((r,i)=>r.profit_rank===i+1&&Number.isFinite(r.profit_score)));
   return {...d,model_version:sd01,official_version:d.official_version||d.model_version,
     ranking_origin:d.forward?"prospective":"historical_control",rows};
  });
 }
 function forwardDays(days){
  return days.filter(d=>d.D>=mx04sStart&&d.model_version===mx04s&&d.status==="READY"&&d.forward);
 }
 function stats(days,size,stake){
  const daily=[],round=x=>Number(x.toFixed(2));
  const total=()=>({seats:0,closed:0,no_fill:0,wins:0,net:0});
  const totals={mx04s:total(),sd01:total()};
  function selected(rows,key){
   const seats=rows.filter(r=>r[key]<=size).sort((a,b)=>a[key]-b[key]);
   requireMatch(seats.length===Math.min(size,rows.length)&&seats.length&&seats.every((r,i)=>r[key]===i+1));
   const s=total();
   for(const r of seats){
    s.seats++;
    if(r.status==="NO_FILL")s.no_fill++;
    if(r.status==="SETTLED"&&Number.isFinite(r.net_return)){
     s.closed++;s.net+=r.net_return;if(r.net_return>0)s.wins++;
    }
   }
   return {...s,codes:seats.map(r=>r.code),pending:s.seats-s.closed-s.no_fill};
  }
  let matched=0;
  for(const d of days){
   const a=selected(d.rows,"profit_rank"),b=selected(d.rows,"sd01_profit_rank");
   const complete=!a.pending&&!b.pending;
   if(complete){
    matched++;
    for(const k of Object.keys(totals.mx04s)){totals.mx04s[k]+=a[k];totals.sd01[k]+=b[k];}
   }
   const outcome=s=>({codes:s.codes,pending:s.pending,pnl_cny:s.pending?null:round(s.net*stake)});
   daily.push({D:d.D,complete,mx04s:outcome(a),sd01:outcome(b),difference_cny:complete?round((a.net-b.net)*stake):null});
  }
  function report({net,...s}){
   return {...s,pnl_cny:matched?round(net*stake):null,win_rate:s.closed?s.wins/s.closed:null,seat_mean:s.seats?net/s.seats:null};
  }
  return {size,stake_cny:stake,matched,days:daily.length,basis:"same_D_both_top_n_complete_no_fill_zero",
   mx04s:report(totals.mx04s),sd01:report(totals.sd01),
   difference_cny:matched?round((totals.mx04s.net-totals.sd01.net)*stake):null,daily};
 }
 return {replayDays,comparisonDays,forwardDays,stats};
})();
