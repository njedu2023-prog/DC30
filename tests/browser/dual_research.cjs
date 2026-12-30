// Run with node tests/browser/dual_research.cjs. No browser, network or market feed.
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const {test} = require("node:test");
const docs = path.resolve(__dirname, "../../docs");
const read = file => JSON.parse(fs.readFileSync(path.join(docs, "data", file), "utf8"));
const window = {DC30View:{mx04s:"MX04-S", sd01:"SD01", mx04sStart:"20261230"}};
vm.runInNewContext(fs.readFileSync(path.join(docs, "outputs/decision/profit_research/dual.js"), "utf8"), {window});
const {replayDays, comparisonDays, forwardDays, stats} = window.DC30Pair;
const research = read("profit-research.json"), replay = read("mx04s-replay.json");
const official = new Map([...research.days, ...research.archives.flatMap(a => read(a.path).days)].map(d => [d.D, d]));
const merge = (source = replay) => replayDays(source, research.model, official);
const stake = 100000;

test("All 413 replay rows inherit outcomes by date and code without altering the official SD01 list", () => {
  const before = JSON.stringify([...official]);
  const days = merge(), controls = comparisonDays(days);
  assert.equal(days.length, 12);
  assert.equal(days.reduce((n,d) => n+d.rows.length, 0), 413);
  assert.equal(forwardDays(days).length, 0);
  for (const [i,d] of days.entries()) {
    assert.equal(d.status, "BACKTEST");
    assert.equal(d.forward, false);
    assert.equal(d.model_version, "MX04-S");
    assert.equal(controls[i].model_version, "SD01");
    const base = official.get(d.D).rows;
    const ranks = new Map(replay.days.find(a => a.D === d.D).rows.map(r => [r.code,r]));
    for (const [idx,r] of d.rows.entries()) {
      const original = base.find(x => x.code === r.code);
      assert.equal(r.profit_rank, idx+1);
      assert.equal(r.profit_rank, ranks.get(r.code).profit_rank);
      assert.equal(r.sd01_profit_rank, original.profit_rank);
      const control = controls[i].rows[original.profit_rank-1];
      for (const field of ["code","net_return","status","sell_date","sell_time","reason"]) {
        assert.equal(r[field], original[field]);
        assert.equal(control[field], original[field]);
      }
    }
  }
  // Results can change when pending exits settle. Recompute expected totals from each day's two rosters.
  for (const n of [1,3,10]) {
    const summary = stats(days,n,stake);
    const ok = r => r.status === "NO_FILL" || (r.status === "SETTLED" && Number.isFinite(r.net_return));
    const paired = days.filter((d,i) => [...d.rows.slice(0,n), ...controls[i].rows.slice(0,n)].every(ok));
    assert.equal(summary.matched, paired.length);
    for (const [key,field] of [["sd01","sd01_profit_rank"],["mx04s","profit_rank"]]) {
      const seats = paired.flatMap(d => d.rows.filter(r => r[field] <= n));
      const pnl = seats.reduce((v,r) => v+(r.status === "NO_FILL" ? 0 : r.net_return),0)*stake;
      assert.equal(summary[key].seats, seats.length);
      assert.equal(summary[key].pnl_cny, paired.length ? Number(pnl.toFixed(2)) : null);
    }
  }
  assert.equal(JSON.stringify([...official]),before);
});

test("Reject mismatched trading dates, versions, ranks, duplicate dates or stock codes", () => {
  for (const corrupt of [
    (d,a,b) => d.D = "20261230", d => d.T = d.D, d => d.U = d.T,
    d => d.ranking_source_sha = "bad", (d,a,b) => a.profit_rank = b.profit_rank,
    (d,a,b) => a.sd01_profit_rank = b.sd01_profit_rank, (d,a,b) => a.code = b.code,
    (d,a,b,file) => file.mx04s_sha256 = "bad", (d,a,b,file) => file.days.push(d)
  ]) {
    const file = structuredClone(replay), d = file.days[0];
    corrupt(d,d.rows[0],d.rows[1],file);
    assert.throws(() => merge(file));
  }
});

test("A missing seat excludes both sides until settlement, NO_FILL uses a zero return, never a win", () => {
  const day = {D:"20261230",model_version:"MX04-S",status:"READY",forward:true,rows:[
    {code:"A",profit_rank:1,sd01_profit_rank:3,status:"NO_FILL",net_return:null},
    {code:"B",profit_rank:2,sd01_profit_rank:1,status:"SETTLED",net_return:.04},
    {code:"C",profit_rank:3,sd01_profit_rank:2,status:"DEFERRED",net_return:null}
  ]};
  const days = forwardDays([day, {...day,D:"20261229"}, {...day,forward:false}, {...day,model_version:"SD01"}]);
  assert.equal(days.length, 1);
  const first = stats(days,1,stake);
  assert.equal(first.mx04s.pnl_cny, 0);
  assert.equal(first.mx04s.win_rate, null);
  assert.equal(first.difference_cny, -4000);
  for (const status of ["DEFERRED","PENDING","EXIT_UNKNOWN","SETTLED"]) {
    day.rows[2].status = status;
    const pending = stats(days,2,stake);
    assert.equal(pending.matched,0);
    assert.equal(pending.mx04s.pnl_cny,null);
    assert.equal(pending.sd01.pnl_cny,null);
    assert.equal(pending.daily[0].sd01.pending,1);
    assert.equal(pending.difference_cny,null);
  }
  day.rows[2].net_return = -.01;
  const final = stats(days,2,stake);
  assert.equal(final.matched,1);
  assert.equal(final.mx04s.pnl_cny,4000);
  assert.equal(final.mx04s.no_fill,1);
  assert.equal(final.mx04s.win_rate,1);
  assert.equal(final.mx04s.seat_mean,.02);
  assert.equal(final.sd01.pnl_cny,3000);
  assert.equal(final.difference_cny,1000);
  const empty = stats([{...day, rows:day.rows.map(r => ({...r,status:"NO_FILL",net_return:null}))}],10,stake);
  assert.equal(empty.matched,1);
  for (const side of [empty.mx04s,empty.sd01]) {
    assert.equal(side.seats,3);
    assert.equal(side.no_fill,3);
    assert.equal(side.pnl_cny,0);
    assert.equal(side.win_rate,null);
  }
});
