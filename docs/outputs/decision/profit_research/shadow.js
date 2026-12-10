(() => {
  "use strict";
  const id = key => document.getElementById("shadow-" + key);
  const pct = (n, signed = true) => Number.isFinite(n) ? (signed && n > 0 ? "+" : "") + (n * 100).toFixed(2) + "%" : "—";
  const date = d => d.slice(0, 4) + "-" + d.slice(4, 6) + "-" + d.slice(6);
  const text = (tag, value) => Object.assign(document.createElement(tag), {textContent:value});
  const titles = {base:"基础版", official:"正式盈4版", shadow:"单源窗口候选版"};
  const fields = {vol_ratio20:"20日量比", amount_ratio20:"20日额比", bias20:"20日乖离", bias30:"30日乖离", bias60:"60日乖离", macd_dif_pct:"MACD DIF", macd_dea_pct:"MACD DEA", macd_hist_pct:"MACD 柱"};
  function table(headers, rows) {
    const scroll=document.createElement("div"), t=document.createElement("table"), head=t.createTHead().insertRow();
    scroll.className="scroll"; scroll.tabIndex=0;
    headers.forEach(v=>head.append(text("th",v)));
    const body=t.createTBody();
    for(const values of rows) {
      const tr=body.insertRow();
      for(const v of values) {
        const td=tr.insertCell(); td.textContent=v;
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
  async function load() {
    const data=await read("exit-study/shadow-comparison.json"), days=[...data.days].reverse();
    const ds=id("date"), size=id("size"), files=id("file");
    if(!days.length) {id("state").textContent="尚无冻结名单。";return;}
    for(const d of days) ds.add(new Option(date(d.D),d.D));
    ds.value=(days.find(d=>d.status==="frozen") || days.find(d=>d.pool.seat_mean!=null) || days[0]).D;
    let preview;
    function render() {
      const d=days.find(x=>x.D===ds.value), n=size.value, host=id("results"), p=data.paired[n];
      host.replaceChildren();
      const status=d.status==="frozen"?"三版已于竞价前冻结。":d.status==="before_start"?"该日只展示原有两版，未补写候选排名。":"该日候选版未取得冻结记录。";
      id("state").textContent=status+" 单源候选版自 "+date(data.start)+" 起前瞻采集。";
      files.hidden=d.status!=="frozen";
      if(!files.hidden) files.href=(live?raw:local)+"shadow-ranks/"+d.D+".json";
      else files.removeAttribute("href");
      const rows=[];
      for(const [k,title] of Object.entries(titles)) {
        const v=d.groups[k]?.[n];
        rows.push(v?[title,pct(v.predicted_mean),v.closed+" / "+v.n,String(v.no_fill),String(v.unknown),pct(v.win_rate,false),
          pct(v.closed_mean),pct(v.seat_mean),v.seat_mean!=null && d.pool.seat_mean!=null?pct(v.seat_mean-d.pool.seat_mean):"—",
          v.auction_known?v.auction_known+" / "+v.n+" · "+pct(v.max_budget_share,false):"—"]:[title,...Array(9).fill("—")]);
      }
      host.append(table(["同日排名","预计净收益","已退出 / 入选","确认未买","待核或持仓","成交胜率","成交净收益","席位净收益","相对全池","竞价有据 / 入选 · 最高占比"],rows));
      const summary=text("p","三版均已冻结且全池结果齐全的日期共 "+p.days+" 天。"+(p.days?" 下表按交易日等权。":" 暂无三版可比的收益结论。"));summary.className="caption";host.append(summary);
      if(p.days) host.append(table(["完整可比日","席位净收益","相对全池","最差一天","预计减实际"],
        Object.entries(titles).map(([k,title])=>{const v=p.versions[k];return [title,pct(v.seat_mean),pct(v.excess),pct(v.worst_day),pct(v.prediction_gap)];})));
      const coverage=d.coverage || preview?.fields;
      id("coverage").textContent=coverage?(d.coverage?"当日冻结输入覆盖":"2026-12-10 技术复核（不计入前瞻业绩）")+" · "+
        Object.entries(fields).map(([k,name])=>name+" "+coverage[k]+"/"+(d.coverage?d.pool.n:preview.n)).join("，")+"。":"该日没有候选版输入覆盖记录。";
    }
    ds.addEventListener("change",render);size.addEventListener("change",render);render();
    try {preview=await read("shadow-window-preview.json");render();} catch {}
  }
  load().catch(()=>{id("state").textContent="模型对照数据暂未加载，请稍后刷新。";});
})();
