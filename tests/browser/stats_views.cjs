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

 const bars=await browser.newPage({viewport:{width,height:920}});
 const vals=[17.34,-8082.10,0,null,8082.10,-4041.05,-75.62,0,0,0];
 await bars.route(root+"**",r=>{const f=new URL(r.request().url()).pathname.slice(6);
  if(f==="data/ledger.json")return r.fulfill({json:{...legend,accounts:legend.accounts.map((a,i)=>({...a,ticket_budget:i===0?50_000:a.ticket_budget,realized_pnl:vals[i]}))}});
  return r.fulfill({path:path.join(docs,f)});});
 await bars.goto(root+"accounts.html");await bars.locator(".pnlWrap").first().waitFor();
 assert.deepEqual(await bars.locator("#accounts th").evaluateAll(h=>h.slice(3).map(c=>c.textContent)),["每笔预算（元）","盈亏占比按10万元","已实现净盈亏（元）"]);
 assert.equal(await bars.locator("#accounts .tools p").count(),0);
 for(const mode of ["rank","desc"]){await bars.selectOption("#accountOrder",mode);
  const v=await bars.locator("#accountBody tr").evaluateAll(rs=>rs.map(tr=>{
   const axis=tr.querySelector(".pnlAxis"),bar=axis.querySelector("i"),ar=axis.getBoundingClientRect(),br=bar?.getBoundingClientRect();
   const rate=tr.cells[4].querySelector("strong"),rateStyle=getComputedStyle(rate);
   return {rate:rate.textContent,rateColor:rateStyle.color,rateWeight:Number(rateStyle.fontWeight),rank:+new URL(tr.querySelector("a").href).searchParams.get("rank"),mid:ar.x+ar.width/2,w:ar.width,
    start:br?.left,end:br?.right,length:br?.width,hidden:getComputedStyle(axis).visibility==="hidden",text:tr.querySelector(".pnlAmount").textContent,
    color:bar&&getComputedStyle(bar).backgroundColor,ink:getComputedStyle(tr.querySelector(".pnlAmount")).color,
    point:bar&&getComputedStyle(bar,"::after").width};
  }));
  for(const x of v){const a=vals[x.rank-1];assert.ok(Math.abs(x.mid-v[0].mid)<1,"shared zero");
   const expected=["+0.02%","-8.08%","0.00%","待核实","+8.08%","-4.04%","-0.08%","0.00%","0.00%","0.00%"];
   assert.equal(x.rate,expected[x.rank-1]);assert.equal(x.rateColor,x.ink);assert.ok(x.rateWeight>=700);
   if(a==null||a===0){assert.equal(x.color,null);assert.equal(x.hidden,a==null);continue;}
   assert.ok(Math.abs(x.length-x.w*0.5*Math.abs(a)/8082.10)<0.05);assert.ok(Math.abs((a>0?x.start:x.end)-x.mid)<0.05);
   assert.equal(x.color,x.ink);assert.equal(x.color,a>0?"rgb(172, 52, 45)":"rgb(23, 107, 72)");
   if(x.rank===1)assert.ok(parseFloat(x.point)>=4 && x.text==="+17.34");
  }}
 await bars.close();
 await fit();assert.deepEqual(errors,[]);await page.close();console.log("PASS published data, ranking, drilldown, tabs, filters, and width",width);
}}finally{await browser.close();}})().catch(e=>{console.error(e);process.exitCode=1;});
