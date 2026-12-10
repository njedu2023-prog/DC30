// Offline browser checks. Set PLAYWRIGHT_MODULE and CHROME_BIN to use an existing installation.
"use strict";
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||"playwright-core");
const assert=require("node:assert/strict"), fs=require("node:fs"), path=require("node:path");
const docs=path.resolve(__dirname,"../../docs"), root="http://localhost/DC30/";
const load=k=>JSON.parse(fs.readFileSync(path.join(docs,"data",k+".json")));
(async()=>{const browser=await chromium.launch({executablePath:process.env.CHROME_BIN||undefined});
try{for(const width of [1440,375]){
 const page=await browser.newPage({viewport:{width,height:920}}),errors=[];page.on("pageerror",e=>errors.push(String(e)));
 await page.route(root+"**",r=>{const url=new URL(r.request().url()),p=path.join(docs,url.pathname.slice(6));return r.fulfill(fs.existsSync(p)?{path:p}:{status:404});});
 const legend=load("ledger"),promo=load("promotion");const metric=page.locator("#metrics strong");
 const fit=async()=>assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),"page too wide");
 await page.goto(root+"accounts.html");await metric.first().waitFor();const total=legend.accounts.reduce((n,a)=>n+a.realized_pnl,0);
 assert.equal(Number((await metric.first().innerText()).replaceAll(",","")),Number(total.toFixed(2)));await fit();
 await page.selectOption("#accountOrder","asc");const rank=legend.accounts.slice().sort((a,b)=>a.realized_pnl-b.realized_pnl||a.rank-b.rank)[0].rank;
 assert.ok((await page.locator("#accountBody a").first().getAttribute("href")).endsWith("?rank="+rank));await page.locator("#accountBody a").first().click();
 await page.locator("#detailBody tr").first().waitFor();assert.equal(await page.locator('#rankTabs [aria-selected="true"]').innerText(),"盈"+rank);
 await page.locator(".tradeFacts summary").first().click();await page.locator(".tradeFacts[open] a").waitFor();
 if(await page.locator('#tradeState option[value="closed"]').count()){await page.selectOption("#tradeState","closed");assert.equal(await page.locator("#detailBody tr").count(),legend.accounts[rank-1].closed_count);}
 await page.click("#historyTab");assert.ok(await page.locator("#tradeState").isHidden());await fit();
 await page.click("#tradeTab");await page.locator("#rankTab1").click();await page.locator("#rankTab1").press("End");
 assert.match(page.url(),/rank=10/);await fit();
 await page.goto(root+"promotion.html");await metric.first().waitFor();const top=promo.by_rank.filter(r=>r.rank<=10),h=top.reduce((n,r)=>n+r.promoted,0),k=top.reduce((n,r)=>n+r.known,0);
 assert.equal(await metric.first().innerText(),k?(100*h/k).toFixed(2)+"%":"待核验");
 assert.equal(await page.locator("#statsBody tr").count(),top.length);
 if(promo.by_rank.length>10){await page.click("#expandRanks");assert.equal(await page.locator("#statsBody tr").count(),promo.by_rank.length);await page.click("#expandRanks");}
 const d=promo.daily.at(-1);if(d){await page.selectOption("#signalDay",d.D);assert.match(await page.locator("#statsBody").innerText(),/\d{6}\.(SH|SZ)/);}
 await fit();assert.deepEqual(errors,[]);await page.close();console.log("PASS published data, ranking, drilldown, tabs, filters, and width",width);
}}finally{await browser.close();}})().catch(e=>{console.error(e);process.exitCode=1;});
