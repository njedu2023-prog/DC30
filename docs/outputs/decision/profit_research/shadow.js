(() => {
  "use strict";
  const id = key => document.getElementById("shadow-" + key);
  const pct = (n, signed = true) => Number.isFinite(n) ? (signed && n > 0 ? "+" : "") + (n * 100).toFixed(2) + "%" : "—";
  const date = d => d.slice(0, 4) + "-" + d.slice(4, 6) + "-" + d.slice(6);
  const text = (tag, value) => Object.assign(document.createElement(tag), {textContent:value});
  const titles = {mx04s:"MX04-S 三席分工模型", sd01:"SD01 三段收益模型", base:"基础版", rank4:"盈4版", original057:"原版 057", shadow:"单源窗口候选版"};
  const {mx04s,sd01,original057,rank4,baseModel,modelName}=window.DC30View;
  const versionIds={mx04s,sd01,base:baseModel,rank4,original057};
  const origins = {official:"正式榜", prospective:"前瞻对照", replay:"历史回放", unavailable:"暂无排名"};
  const fields = {vol_ratio20:"20日量比", amount_ratio20:"20日额比", bias20:"20日乖离", bias30:"30日乖离", bias60:"60日乖离", macd_dif_pct:"MACD DIF", macd_dea_pct:"MACD DEA", macd_hist_pct:"MACD 柱"};
  function table(headers, rows) {
    const scroll=document.createElement("div"), t=document.createElement("table"), head=t.createTHead().insertRow();
    scroll.className="scroll"; scroll.tabIndex=0;
    headers.forEach(v=>head.append(text("th",v)));
    const body=t.createTBody();
    for(const values of rows) {
      const tr=body.insertRow();
      for(const v of values) {
        const td=tr.insertCell();
        if(v instanceof Node){td.append(v);continue;}
        td.textContent=v;
        if (v.startsWith("+")) td.className="up";
        if (v.startsWith("-")) td.className="down";
      }
    }
    scroll.append(t); return scroll;
  }
  const live=location.hostname==="njedu2023-prog.github.io" && location.pathname.startsWith("/DC30/");
  const local="../../../data/", raw="https://raw.githubusercontent.com/njedu2023-prog/DC30/main/docs/data/";
  async function read(path) {
    for(const root of live?[raw,local]:[local]) {
      try {const r=await fetch(root+path,{cache:"no-store",signal:AbortSignal.timeout(9000)});if(r.ok)return await r.json();} catch {}
    }
    throw Error("无法读取对照数据");
  }
  const ds=id("date"), size=id("size"), files=id("file");
  let data=null, preview=null, loading=false, selectedDate="";
  function modelCell(key,origin) {
    const label=text("span",titles[key]+(origin?" · "+origins[origin]:""));
    label.className="comparison-name";
    if(data?.deployed_profit_release?.id && versionIds[key]===data.deployed_profit_release.id){
      const badge=text("span","当前出榜模型");badge.className="model-current";label.append(badge);
    }
    return label;
  }
  function renderRelease(){
    const host=id("release"),release=data?.deployed_profit_release;
    host.hidden=!release?.id||!/^\d{8}$/.test(release.effective_from);host.replaceChildren();
    if(host.hidden)return;
    const name=text("strong","当前出榜模型 · "+modelName(release.id));name.className="model-current";
    host.append(name,text("span","自信号日 "+date(release.effective_from)+" 起"));
    const last=data.days.reduce((latest,d)=>d.official_version&&(!latest||d.D>latest.D)?d:latest,null);
    if(last)host.append(text("span","最近冻结名单 "+date(last.D)+" · "+modelName(last.official_version)));
    if(release.id===mx04s)host.append(text("span","MX04-S 按三席分工排名。参考分不计入预计净收益和预测偏差。"));
  }
  function pairedTable(host,label,p,keys) {
    const days=p?.days||0;
    const note=text("p",label+" · 完整可比 "+days+" 天"+(days?"，按交易日等权。":"。"));
    note.className="caption";host.append(note);
    if(!days)return;
    const rows=keys.map(k=>{
      const v=p.versions[k]||(k==="rank4"?p.versions.official:null);
      return [modelCell(k),pct(v?.seat_mean),pct(v?.excess),pct(v?.worst_day),pct(v?.prediction_gap)];
    });
    host.append(table(["模型","席位净收益","相对全池","最差一天","预计减席位收益"],rows));
  }
  const yuan=new Intl.NumberFormat("zh-CN",{minimumFractionDigits:2,maximumFractionDigits:2,signDisplay:"exceptZero"});
  function drawTotals(){
    const host=id("totals"),scope=id("scope").value;
    const groups=data?.cumulative?.[scope]?.[size.value];
    host.replaceChildren();
    if(!groups){host.textContent="该范围的累计数据待发布。";return;}
    const rows=[],pending=[];
    for(const key of Object.keys(titles)){
      const title=modelCell(key);
      const g=groups[key];
      rows.push(g?.days?[title,date(g.first)+" 至 "+date(g.last),String(g.days),pct(g.predicted_mean),g.closed+" / "+g.n,String(g.no_fill),
        g.positive+" / "+g.closed,pct(g.win_rate,false),pct(g.closed_mean),pct(g.known_seat_mean)+"（"+g.known+" 席）",
        Number.isFinite(g.realized_equal_budget_cny)?yuan.format(g.realized_equal_budget_cny):"—",
        pct(g.excess)+"（"+g.paired_days+" 日）"]:[title,"暂无记录","0",...Array(9).fill("—")]);
      if(g?.days)pending.push([modelCell(key),String(g.awaiting_entry),String(g.holding),String(g.unverified),
        g.auction_below_budget+" / "+g.auction_known,pct(g.max_budget_share,false)]);
    }
    host.append(table(["模型","信号日期范围","天数","预计净收益","已退出 / 入选","确认未买","盈利 / 已退出","成交胜率","成交净收益","已核验席位净收益","累计模拟盈亏（元）","相对全池"],rows));
    if(pending.length)host.append(table(["执行状态","待买入","持仓或顺延","待核验","竞价金额低于预算 / 有据","预算占竞价额最高比"],pending));
  }
  function render() {
    const d=data?.days.find(x=>x.D===ds.value), n=size.value, host=id("results");
    host.replaceChildren();renderRelease();drawTotals();
    const stocks=id("comparison-file");
    const expected=d&&/^\d{8}$/.test(d.D)?"exit-study/comparisons/"+d.D+".json":null;
    stocks.hidden=!expected||d.comparison_path!==expected;
    if(stocks.hidden)stocks.removeAttribute("href");else stocks.href=(live?raw:local)+expected;
    const replay=id("replay-file");
    replay.hidden=!(d?.origins?.mx04s==="replay"&&d.replay_path==="mx04s-replay.json");
    if(replay.hidden)replay.removeAttribute("href");else replay.href=(live?raw:local)+d.replay_path;
    files.hidden=d?.status!=="frozen";
    if(!files.hidden) files.href=(live?raw:local)+"shadow-ranks/"+d.D+".json";
    else files.removeAttribute("href");
    if(!d){id("state").textContent="尚无冻结名单。";id("coverage").textContent="";return;}
    id("state").textContent="结果核验截至 "+date(data.as_of)+" · 单源候选版自 "+date(data.start)+" 起前瞻采集。";
    if(!replay.hidden)id("state").append(" 当日正式榜为 SD01，MX04-S 由当日输入事后复算，仅计入历史回放。");
    const rows=[];
    for(const k of Object.keys(titles)) {
      const v=(d.groups[k]||((d.official_version?d.official_version===versionIds[k]:k==="rank4")?d.groups.official:null))?.[n];
      const origin=d.origins?.[k] || (!v?"unavailable":(d.official_version?d.official_version===versionIds[k]:k==="rank4")?"official":"prospective");
      const label=modelCell(k,origin);
      rows.push(v?[label,pct(v.predicted_mean),v.closed+" / "+v.n,String(v.no_fill),String(v.unknown),pct(v.win_rate,false),
        pct(v.closed_mean),pct(v.seat_mean),v.seat_mean!=null && d.pool.seat_mean!=null?pct(v.seat_mean-d.pool.seat_mean):"—",
        v.auction_known?v.auction_known+" / "+v.n+" · "+pct(v.max_budget_share,false):"—"]:[label,...Array(9).fill("—")]);
    }
    host.append(table(["同日排名","预计净收益","已退出 / 入选","确认未买","待核或持仓","成交胜率","成交净收益","席位净收益","相对全池","竞价有据 / 入选 · 最高占比"],rows));
    pairedTable(host,"MX04-S 与 SD01 竞价前冻结对照",data.paired_mx04s?.[n],["mx04s","sd01"]);
    pairedTable(host,"SD01 与原版 057 竞价前冻结对照",data.paired_sd01?.[n],["sd01","original057"]);
    pairedTable(host,"基础、盈4与单源窗口前瞻对照",data.paired?.[n],["base","rank4","shadow"]);
    pairedTable(host,"盈4与原版 057 竞价前冻结对照",data.paired_057?.[n],["rank4","original057"]);
    const coverage=d.coverage || preview?.fields;
    id("coverage").textContent=coverage?(d.coverage?"当日冻结输入覆盖":"2026-12-10 技术复核（不计入前瞻业绩）")+" · "+
      Object.entries(fields).map(([k,name])=>name+" "+coverage[k]+"/"+(d.coverage?d.pool.n:preview.n)).join("，")+"。":"该日没有候选版输入覆盖记录。";
  }
  async function refresh() {
    if(loading||document.hidden)return;
    loading=true;
    try{
      const latest=await read("exit-study/shadow-comparison.json?minute="+Math.floor(Date.now()/60000));
      if(!Array.isArray(latest.days)||!/^\d{8}$/.test(latest.as_of))throw Error();
      if(data&&latest.as_of<data.as_of)return;
      const days=[...latest.days].sort((a,b)=>b.D.localeCompare(a.D));
      const keep=days.some(d=>d.D===selectedDate)?selectedDate:days[0]?.D;
      ds.replaceChildren(...days.map(d=>new Option(date(d.D),d.D)));
      if(keep)ds.value=keep;
      data=latest;render();
    }catch{
      id("state").textContent=data?"更新暂未取得，当前数据核验截至 "+date(data.as_of)+"。":"模型对照数据暂未加载。";
    }finally{loading=false;}
  }
  const historyButton=id("history");
  historyButton.addEventListener("click",()=>{
    const history=historyButton.getAttribute("aria-pressed")!=="true";
    historyButton.setAttribute("aria-pressed",String(history));
    id("date-control").hidden=history;
    id("scope-control").hidden=!history;
    id("daily-panel").hidden=history;
    id("history-panel").hidden=!history;
    if(history)drawTotals();
  });
  ds.addEventListener("change",()=>{selectedDate=ds.value;render();});
  size.addEventListener("change",render);
  id("scope").addEventListener("change",drawTotals);
  document.addEventListener("visibilitychange",refresh);
  window.setInterval(refresh,60000);
  void refresh();
  read("shadow-window-preview.json").then(x=>{preview=x;if(data)render();}).catch(()=>{});
})();
