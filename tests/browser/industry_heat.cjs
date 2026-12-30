// Same PLAYWRIGHT_MODULE and CHROME_BIN as home_theme.cjs. Only checked-in DC30 data.
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright-core");
const docs = path.resolve(__dirname, "../../docs");
const base = "http://localhost/DC30/";
const types = {".html":"text/html; charset=utf-8", ".js":"text/javascript", ".css":"text/css", ".json":"application/json"};

async function serve(route) {
  const url = route.request().url();
  if (!url.startsWith(base)) return route.abort();
  const file = new URL(url).pathname.slice("/DC30/".length) || "index.html";
  try {
    return await route.fulfill({body:await fs.readFile(path.join(docs,file)), contentType:types[path.extname(file)]});
  } catch {
    return route.fulfill({status:404, body:""});
  }
}

async function exercise(page, width) {
  const $ = selector => page.locator(selector);
  const dialog = $("#heatDialog"), details = $("#heatDetails");
  const tiles = $("#heatGrid button[data-industry]"), rowButtons = $("#rankBody .industryCol button[data-industry]");
  const sectors = buttons => buttons.evaluateAll(nodes => nodes.map(n => n.dataset.industry));
  async function checkTotals(date, total, chain, count) {
    assert.ok((await $("#heatDate").innerText()).includes(date));
    for (const [selector,value] of [["#heatTotal",total],["#heatChain",chain],["#heatCount",count]]) {
      assert.equal(parseInt(await $(selector).innerText(),10), value);
    }
  }
  async function checkLayout() {
    assert.ok(await dialog.evaluate(d => {
      const r = d.getBoundingClientRect();
      return r.x >= -1 && r.right <= innerWidth+1 && r.y >= -1 && r.bottom <= innerHeight+1
        && d.scrollWidth <= d.clientWidth+1 && document.documentElement.scrollWidth <= innerWidth+1;
    }), "Heatmap fits the viewport at "+width+"px");
  }
  async function allPages() {
    assert.ok(await $("#heatPrev").isDisabled());
    const names = [];
    for (let i=0; i<10; i++) {
      names.push(...await sectors(tiles));
      if (await $("#heatNext").isDisabled()) return names;
      await $("#heatNext").click();
    }
    assert.fail("Heatmap pagination never ended");
  }

  await page.route("**/*", serve);
  await page.goto(base+"?d=20261230");
  await rowButtons.first().waitFor();
  assert.equal(await rowButtons.count(),10);
  assert.match(await $("#rankTable th.industryCol").innerText(), /行业热度分值/);
  await $("#heatOpen").click();
  await dialog.waitFor();
  await checkTotals("2026-12-30",41,8,28);
  assert.equal(await tiles.first().getAttribute("data-industry"), "电池");
  assert.match(await tiles.first().innerText(), /7\s*家/);
  assert.match(await details.innerText(), /电池[\s\S]*100\s*分/);
  // 盈28 is outside the ten visible rows, but belongs to the same industry.
  assert.match(await details.innerText(), /石大胜华/);
  assert.match(await details.locator("svg").getAttribute("aria-label"), /12-24 0 .*12-25 75 .*12-28 75 .*12-29 0 .*12-30 100/);
  await checkLayout();
  await details.locator(".dh-goto").click();
  assert.equal(await $("#rankBody .dc-heat-match").count(),6);
  await $("#toggleAll").click();
  await $("#heatOpen").click();
  const market = await allPages();
  assert.equal(market.length,28);
  assert.equal(new Set(market).size,28);
  assert.ok(market.includes("房地产开发"));
  await $("#heatPrev").click();
  assert.ok(await $("#heatNext").isEnabled());
  await $("#heatListed").click();
  const listed = await allPages();
  assert.equal(listed.length,22);
  assert.ok(listed.includes("小金属") && !listed.includes("房地产开发"));
  await $("#heatAll").click();
  await page.keyboard.press("Escape");
  await dialog.waitFor({state:"hidden"});

  await $("#toggleAll").click();
  assert.equal(await rowButtons.count(),31);
  assert.deepEqual(new Set(await sectors(rowButtons)),new Set(listed));
  for (const [name, score] of [["工业金属",14],["专业工程",29],["小金属",43],["电池",100]]) {
    const button = rowButtons.and($('[data-industry="'+name+'"]')).first();
    assert.equal(await button.locator("b").innerText(), String(score));
    await button.click();
    await dialog.waitFor();
    assert.ok((await details.innerText()).includes(name));
    assert.equal(await tiles.filter({hasText:name}).count(),1);
    await checkLayout();
    await $("#heatClose").click();
  }
  await $("#prev").click();
  await $("#rankBody .industryCol button[data-industry='汽车零部件']").first().waitFor();
  await $("#heatOpen").click();
  await checkTotals("2026-12-29",60,7,32);
  await checkLayout();
  await $("#heatClose").click();
  // Never paint another session's sectors on a new list, even if it arrives late.
  if (width === 1440) {
    const key = base+"data/industries/20261230.json";
    const raw = JSON.parse(await fs.readFile(path.join(docs,"data/industries/20261230.json")));
    let release, began;
    const gate = new Promise(r => release=r), started = new Promise(r => began=r);
    await page.route(key, async route => {
      began();
      await gate;
      await route.fulfill({json:raw});
    });
    try {
      await $("#next").click();
      await started;
      assert.ok(await $("#heatOpen").isDisabled());
      await $("#prev").click();
      await rowButtons.first().waitFor();
      const received = page.waitForResponse(key);
      release();
      await received;
      await $("#heatOpen").click();
      await checkTotals("2026-12-29",60,7,32);
      await $("#heatClose").click();
    } finally {
      release();
      await page.unroute(key);
    }
    raw.heat.sectors[0].codes.push(raw.heat.sectors[0].codes[0]);
    await page.route(key, route=>route.fulfill({json:raw}));
    await $("#next").click();
    await $("#heatOpen").click();
    await $("#heatMissing").waitFor();
    assert.equal(await rowButtons.count(),0);
    assert.equal(await $("#rankBody tr").count(),10);
    assert.ok(await $("#heatContent").isHidden());
    await $("#heatClose").click();
  }
  console.log("PASS DC30 industry heatmap at "+width+"px");
}

async function main() {
  const browser = await chromium.launch({executablePath:process.env.CHROME_BIN || undefined});
  try {
    for (const width of [1440,375]) {
      const page = await browser.newPage({viewport:{width,height:width===375 ? 750 : 900},hasTouch:width===375});
      page.setDefaultTimeout(6500);
      const errors = [];
      page.on("pageerror",e=>errors.push(e.message));
      await exercise(page,width);
      assert.deepEqual(errors,[]);
      await page.close();
    }
  } finally {
    await browser.close();
  }
}
main().catch(error=>{console.error(error);process.exitCode=1;});
