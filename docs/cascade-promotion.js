"use strict";
(async () => {
  const { $, el, set, date, num, pct, cell, msg, read } = window.DC30View;
  const body = $("statsBody");
  try {
    const { data } = await read("promotion.json");
    if (!Array.isArray(data?.by_rank)) throw new Error("缺少分名次统计");
    const rows = data.by_rank.filter(r => Number.isInteger(r?.rank) && r.rank > 0);
    const fragment = document.createDocumentFragment();
    for (const r of rows) {
      const tr = el("tr");
      cell(tr, "晋" + r.rank);
      for (const key of ["signals", "known", "promoted"]) cell(tr, num(r[key]) ? r[key] : "待核实");
      cell(tr, r.known > 0 ? pct(r.rate) : "待核验");
      fragment.append(tr);
    }
    body.replaceChildren(fragment);
    if (data.as_of) set("statsDate", "截至 " + date(data.as_of));
    msg("statsNote", rows.some(r => r.known > 0) ? "" : "正式名单尚无可核验的次日结果。");
  } catch {
    body.replaceChildren();
    msg("statsNote", "晋级统计暂不可用。");
  }
})();
