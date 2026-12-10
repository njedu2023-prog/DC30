// Run with PLAYWRIGHT_MODULE and CHROME_BIN as in cascade_ui.cjs.
"use strict";
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright-core");
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");

const docs = path.resolve(__dirname, "../../docs");
const base = "http://localhost/DC30/";
const types = { ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css" };
const date = "20261201";
const rows = [true, false, null].map((promoted, i) => ({
  code: "60000" + i + ".SH", name: "样本" + (i + 1), promotion_rank: i + 1, profit_rank: 3 - i,
  promotion_probability: 0.5 - i / 10, profit_score: i / 100
}));
const day = { D: date, T: "20261202", U: "20261203", status: "READY", rows };
const stats = {
  as_of: "20261204", scope: "FORWARD_ONLY",
  daily: [{ D: date, observations: rows.map(({ code }, i) => ({ code, promoted: [true, false, null][i] })) }],
  by_rank: [{ rank: 1, signals: 4, known: 3, promoted: 2, rate: 2 / 3 }]
};

async function run() {
  const browser = await chromium.launch({ executablePath: process.env.CHROME_BIN || undefined });
  try {
    const page = await browser.newPage();
    page.setDefaultTimeout(6000);
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    let promotion = stats;
    await page.route(base + "**", async route => {
      const file = new URL(route.request().url()).pathname.slice("/DC30/".length) || "index.html";
      const json = { "data/promotion.json": promotion, "data/latest.json": day, "data/history.json": { dates: [date] } };
      if (json[file]) return route.fulfill({ json: json[file] });
      if (types[path.extname(file)] && !file.includes("/")) {
        try {
          return await route.fulfill({ body: await fs.readFile(path.join(docs, file)), contentType: types[path.extname(file)] });
        } catch (e) {
          if (e.code !== "ENOENT") throw e;
        }
      }
      return route.fulfill({ status: 404, body: "" });
    });

    await page.goto(base);
    for (const [i, expected] of ["已封二板", "未封二板", "待核验"].entries()) {
      const result = page.locator("#rankBody tr").filter({ hasText: rows[i].code }).locator(".resultCol");
      await result.getByText(expected, { exact: true }).waitFor();
    }
    assert.equal(await page.locator("#promotionStats, #statsBody").count(), 0);
    await page.getByRole("link", { name: /晋级累计统计/ }).click();
    await page.waitForURL("**/promotion.html");
    assert.equal(await page.title(), "DC30 · 晋级累计统计");
    assert.equal(await page.getByRole("heading", {level: 1}).innerText(), "晋级累计统计");
    await page.getByRole("cell", { name: "66.67%", exact: true }).waitFor();
    assert.deepEqual(await page.locator("table tbody tr").first().locator("td").allTextContents(),
      ["晋1", "4", "3", "2", "66.67%"]);

    promotion = { ...stats, by_rank: [{ rank: 1, signals: 1, known: 0, promoted: 0, rate: null }] };
    await page.goto(base + "#promotionStats");
    await page.waitForURL("**/promotion.html");
    await page.getByRole("cell", { name: "待核验", exact: true }).waitFor();
    assert.equal(await page.locator("table tbody tr").count(), 1);

    promotion = null;
    await page.reload();
    await page.getByText(/晋级统计暂不可用|统计.*读取失败|统计.*暂不可用/).first().waitFor();
    assert.equal(await page.locator("table tbody tr").count(), 0);
    assert.deepEqual(errors, []);
    console.log("PASS promotion page navigation, legacy bookmark, verified, pending and missing results");
  } finally {
    await browser.close();
  }
}
run().catch(error => { console.error(error); process.exitCode = 1; });
