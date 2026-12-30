// Run with PLAYWRIGHT_MODULE and CHROME_BIN as in cascade_ui.cjs.
"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright-core");

const root = path.resolve(__dirname, "../../docs");
const base = "http://localhost/DC30/";
const assetTypes = { ".html": "text/html; charset=utf-8", ".css": "text/css", ".js": "text/javascript" };
const pendingDate = "20261126";
const emptyDate = "20261125";
const shortDate = "20261124";
const currentDate = "20261204";

function makeDay(date, count) {
  return {
    D: date, T: "20261207", U: "20261208", status: "READY", forward: true,
    exit_clock: "13:01", model_version: "ui-fixture", upstream_sha: "1".repeat(40),
    frozen_at: "2026-12-04T19:23:00+08:00",
    rows: Array.from({ length: count }, (_, i) => ({
      code: "600" + String(i + 1).padStart(3, "0") + ".SH", name: "样本股票" + (i + 1),
      profit_rank: count - i, promotion_rank: i + 1,
      profit_score: (i - 4) / 100, promotion_probability: 1 / (i + 2)
    }))
  };
}
function report(day) {
  return { D: day.D, T: day.T, U: day.U, exit_clock: "13:01", round_trip_cost: 0.0045,
    as_of: day.D, rows: day.rows.map(r => ({ code: r.code, status: "PENDING", net_return: null })) };
}
const latest = makeDay(currentDate, 13);
const few = { ...makeDay(shortDate, 2), T: "20261125", U: "20261126" };
const data = new Map([
  ["latest.json", latest], [`days/${currentDate}.json`, latest], [`days/${shortDate}.json`, few],
  [`days/${emptyDate}.json`, { D: emptyDate, status: "EMPTY", rows: [] }],
  [`days/${pendingDate}.json`, { D: pendingDate, status: "DATA_PENDING", rows: [] }],
  [`exits/${currentDate}.json`, report(latest)], [`exits/${shortDate}.json`, report(few)],
  ["history.json", { dates: [shortDate, emptyDate, pendingDate, currentDate] }],
  ["promotion.json", { by_rank: [], daily: [], as_of: "20261206" }]
]);
function industryReport(day) {
  return { D: day.D, upstream_sha: day.upstream_sha, source_blob:"2".repeat(40),
    rows: day.rows.map(r => ({ code:r.code, industry:"行业"+r.code })).reverse() };
}
const currentIndustries = industryReport(latest);
data.set("industries/"+latest.D+".json", currentIndustries);
data.set("industries/"+few.D+".json", industryReport(few));
async function serve(route) {
  const key = decodeURIComponent(new URL(route.request().url()).pathname).slice("/DC30/".length);
  if (key.startsWith("data/")) {
    const item = data.get(key.slice(5));
    return item ? route.fulfill({ json: item }) : route.fulfill({ status: 404, body: "" });
  }
  const file = key || "index.html";
  if (!/^[\w.-]+\.(?:html|js|css)$/.test(file)) return route.fulfill({ status: 404, body: "" });
  try {
    const body = await fs.readFile(path.join(root, file));
    return route.fulfill({ body, contentType: assetTypes[path.extname(file)] });
  } catch {
    return route.fulfill({ status: 404, body: "" });
  }
}
async function rowCount(page, expected) {
  await page.waitForFunction(n => document.querySelectorAll("#rankBody tr").length === n, expected);
}
async function checkIndustryColumn(page, row, expectedStock) {
  const nameHeader = page.locator("#rankTable th.nameCol");
  const industryHeader = page.locator("#rankTable th.nameCol + th.industryCol");
  assert.ok(await nameHeader.isVisible());
  assert.doesNotMatch(await nameHeader.innerText(), /行业/);
  assert.ok(await industryHeader.isVisible());
  assert.equal((await industryHeader.innerText()).trim(), "行业热度分值");
  assert.equal(await row.locator("td.nameCol .stock").innerText(), expectedStock.name);
  const industry = row.locator("td.nameCol + td.industryCol");
  assert.ok(await industry.isVisible());
  assert.equal(await industry.innerText(), "行业"+expectedStock.code);
  assert.equal(await industry.evaluate(c => c.cellIndex), await industryHeader.evaluate(c => c.cellIndex));
}
async function checkLayout(page, width) {
  const colors = await page.evaluate(() => {
    const style = selector => getComputedStyle(document.querySelector(selector));
    return {
      header: style("header").backgroundColor,
      headerHeight: document.querySelector(".head").getBoundingClientRect().height,
      headingSize: style(".brand h1").fontSize,
      pendingBadge: style("#rankBody .truthBadge.pending").backgroundColor,
      body: style("body").backgroundColor,
      navEdge: style(".workspace").borderTopColor,
      navRadius: style(".workspace").borderRadius,
      activeButton: style('#byProfit').backgroundColor,
      stripe: style(".summary").borderLeftWidth,
      profit: style(".profitBadge").backgroundColor,
      promotion: style(".promotionBadge").backgroundColor,
      docFits: document.documentElement.scrollWidth <= window.innerWidth + 1
    };
  });
  assert.equal(colors.header, "rgb(23, 36, 33)");
  assert.equal(colors.body, "rgb(244, 246, 247)");
  assert.equal(colors.headingSize, "16px");
  if (width >= 800) assert.ok(Math.abs(colors.headerHeight - 48) <= 1, "DC20 desktop header height");
  assert.equal(colors.pendingBadge, "rgb(255, 245, 217)");
  assert.equal(colors.navEdge, "rgb(220, 227, 224)");
  assert.equal(colors.navRadius, "8px");
  assert.equal(colors.activeButton, "rgb(232, 244, 240)");
  assert.equal(colors.stripe, "5px");
  assert.equal(colors.profit, "rgb(255, 243, 222)");
  assert.equal(colors.promotion, "rgb(237, 245, 255)");
  assert.ok(colors.docFits, "The page must fit its viewport");
  const first = page.locator("#rankBody tr").first();
  const row = await first.evaluate(tr => {
    const visibleText = text => {
      const walker = document.createTreeWalker(tr, NodeFilter.SHOW_TEXT);
      for (let node = walker.nextNode(); node; node = walker.nextNode()) {
        const begin = node.data.indexOf(text);
        if (begin < 0) continue;
        const range = new Range();
        range.setStart(node, begin);
        range.setEnd(node, begin + text.length);
        const bounds = range.getBoundingClientRect();
        if (bounds.width) return bounds;
      }
      return null;
    };
    const code = visibleText("600013.SH"), name = visibleText("样本股票13");
    return { height: tr.getBoundingClientRect().height,
      sameLine: !!code && !!name && Math.min(code.bottom, name.bottom) > Math.max(code.top, name.top) &&
        code.right <= name.left + 1 };
  });
  assert.ok(row.sameLine, "Read stock code before name on the same line");
  assert.ok(Math.abs(row.height - (width <= 1100 ? 50 : 38)) <= 1, "Reference body row height " + row.height);
  assert.equal(await first.locator(".stock").evaluate(el => getComputedStyle(el).fontWeight), "700");
  const gaps=await first.evaluate(tr=>Array.from(tr.querySelectorAll(".rankCol"),cell=>{
    const badge=cell.querySelector(".rankBadge").getBoundingClientRect();
    const phone=cell.querySelector(".phoneMetric"),other=phone.getBoundingClientRect().width?phone:cell.nextElementSibling;
    const text=new Range();text.selectNodeContents(other);
    return text.getBoundingClientRect().left-badge.right;
  }));
  assert.ok(gaps.length===2 && gaps.every(x=>x>=0 && x<=7), "Ranks should sit next to values: "+gaps);
  const heading=page.locator("#rankTable th.exitCol");
  assert.doesNotMatch(await heading.textContent(), /（到期）/);
  console.log("rank/value gaps",width,gaps);
  return row.height;
}
async function exercise(page, width) {
  await page.route(base + "**", serve);
  await page.goto(base);
  await rowCount(page, 10);
  await page.locator("#rankBody tr").first().locator("td:last-child").filter({ hasText: "2026-12-08" }).waitFor();
  assert.equal(await page.locator("#byProfit").getAttribute("aria-pressed"), "true");
  assert.equal(await page.locator("#rowCount,#poolCount,#onlyTen,#search").count(), 0);
  const top = page.locator("#rankBody tr").first();
  await top.locator("td.industryCol").filter({hasText:"行业600013.SH"}).waitFor();
  assert.equal(await page.locator("#rankTable .pathCol, #rankTable .changeCol, #pathDialog, #pathSource").count(), 0);
  assert.doesNotMatch(await page.locator("body").innerText(), /连板路径|路径变化|首板起点/);
  await checkIndustryColumn(page, top, latest.rows[12]);
  const height = await checkLayout(page, width);
  assert.equal(await top.locator(".estimatedProfit:visible").evaluate(el=>getComputedStyle(el).fontWeight),"700");
  assert.equal(await page.locator("section#method,#provenance").count(),0);
  assert.match(await page.locator("#modelLink").getAttribute("href"), /models\.html\?d=20261204$/);
  assert.equal(await page.locator("nav.workspace a[href*='profit_research']").count(), 1);
  assert.equal(await page.locator("#downloadRows").isVisible(), true);
  const toggle = page.locator("#toggleAll");
  assert.ok(await toggle.evaluate(b => !!(document.querySelector("#rankTable")
    .compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING)), "Expand button must follow the table");
  async function checkToggleColor() {
    for (const hover of [false, true]) {
      if (hover) await toggle.hover(); else await page.mouse.move(0, 0);
      const [text, arrow, body] = await toggle.evaluate(b =>
        [getComputedStyle(b).color, getComputedStyle(b, "::after").color, getComputedStyle(document.body).color]);
      assert.deepEqual([text, arrow], [body, body], "Toggle text and arrow should match body text");
    }
  }
  await checkToggleColor();
  await toggle.click();
  await rowCount(page, 13);
  await checkToggleColor();
  await toggle.click();
  await rowCount(page, 10);
  await toggle.click();
  await page.locator("#byPromo").click();
  await rowCount(page, 10);
  await checkIndustryColumn(page, top, latest.rows[0]);
  await toggle.click();
  await page.locator("#datePicker").selectOption(shortDate);
  await rowCount(page, 2);
  await top.locator("td:last-child").filter({hasText:"2026-11-26"}).waitFor();
  await top.locator("td.industryCol").filter({hasText:"行业600001.SH"}).waitFor();
  await checkIndustryColumn(page, top, few.rows[0]);
  const [download]=await Promise.all([page.waitForEvent("download"),page.locator("#downloadRows").click()]);
  const csv=await fs.readFile(await download.path(),"utf8");
  assert.match(csv, /"行业"/);assert.doesNotMatch(csv.split("\r\n")[0], /路径/);
  assert.match(csv, /"行业600001.SH"/);
  assert.equal(await toggle.isVisible(), false);
  await page.locator("#datePicker").selectOption(currentDate);
  await rowCount(page, 10);
  await page.locator("#datePicker").selectOption(emptyDate);
  await page.locator("#rankEmpty").filter({ hasText: "0 只" }).waitFor();
  assert.equal(await toggle.isVisible(), false);
  assert.equal(await page.locator(".summary").getAttribute("data-state"), "normal");
  await page.locator("#datePicker").selectOption(pendingDate);
  await page.locator("#rankEmpty").filter({ hasText: /未齐|未齐备/ }).waitFor();
  await rowCount(page, 0);
  assert.equal(await page.locator(".summary").getAttribute("data-state"), "pending");
  assert.doesNotMatch(await page.locator("#rankEmpty").innerText(), /0 只/);
  console.log(`PASS DC30 homepage at ${width}px, ranking rows ${height}px`);
}
async function checkIndustryIntegrity(page) {
  const key="industries/"+latest.D+".json", original=currentIndustries;
  for (const invalid of [
    {...original,D:shortDate}, {...original,upstream_sha:"3".repeat(40)},
    {...original,rows:original.rows.slice(1)},
    {...original,rows:original.rows.map((r,i)=>i===1?original.rows[0]:r)}
  ]) {
    data.set(key,invalid);
    await page.goto(base);await rowCount(page,10);
    await page.waitForLoadState("networkidle");
    assert.equal(await page.locator("#rankBody td.industryCol").first().innerText(),"行业待核");
  }
  // A missing industry is limited to its stock, leaving other rows usable.
  data.set(key, {...original, rows:original.rows.map((r,i)=>i===0?{...r,industry:null}:r)});
  await page.goto(base);await rowCount(page,10);
  await page.locator("#rankBody tr").nth(1).locator("td.industryCol").filter({hasText:"行业600012.SH"}).waitFor();
  assert.equal(await page.locator("#rankBody td.industryCol").first().innerText(),"行业待核");
  data.set(key, original);
  // An older day's outstanding response must not replace the new day's industry cells.
  let arrived,release;
  const started=new Promise(r=>arrived=r),gate=new Promise(r=>release=r);
  const delayed=base+"data/industries/"+shortDate+".json";
  await page.route(delayed,async route=>{arrived();await gate;await route.fulfill({json:industryReport(few)});});
  const current = page.locator("#rankBody td.industryCol").first();
  try {
    await page.goto(base);await current.filter({hasText:"行业600013.SH"}).waitFor();
    await page.locator("#datePicker").selectOption(shortDate);await started;
    await page.locator("#datePicker").selectOption(currentDate);await rowCount(page,10);
    await current.filter({hasText:"行业600013.SH"}).waitFor();
    const late=page.waitForResponse(delayed); release();await (await late).finished();
    await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
    assert.equal(await current.innerText(),"行业600013.SH");
  } finally { release();await page.unroute(delayed); }
}
async function main() {
  const browser = await chromium.launch({ executablePath: process.env.CHROME_BIN || undefined });
  try {
    for (const width of [1440, 375]) {
      const page = await browser.newPage({ viewport: { width, height: 900 }, hasTouch: width < 600 });
      page.setDefaultTimeout(6500);
      const errors = [], unexpectedRequests = [];
      page.on("request", r => { if (new URL(r.url()).pathname.includes("/data/paths/")) unexpectedRequests.push(r.url()); });
      page.on("pageerror", error => errors.push(error.message));
      await exercise(page, width);
      if(width===1440)await checkIndustryIntegrity(page);
      assert.deepEqual(unexpectedRequests, []);
      assert.deepEqual(errors, []);
      await page.close();
    }
  } finally {
    await browser.close();
  }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
