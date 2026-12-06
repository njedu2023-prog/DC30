/* Optional dev smoke test: PLAYWRIGHT_MODULE=... CHROME_BIN=... node tests/browser/cascade_ui.cjs */
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||"playwright-core");
const fs=require("node:fs"),path=require("node:path"),http=require("node:http"),assert=require("node:assert/strict");
const root=path.resolve(__dirname,"../../docs");const files=["index.html","cascade.css","cascade.js"];
const row=(i,n)=>({name:"股票"+i,code:"TEST"+String(i).padStart(3,"0"),promotion_rank:i,profit_rank:n-i+1,promotion_probability:1/(i+1),profit_score:(8-i)/100});
const day={D:"20261204",T:"20261207",U:"20261208",status:"READY",model_version:"test",upstream_sha:"a".repeat(40),rows:Array.from({length:17},(_,i)=>row(i+1,17))};
const data={"latest.json":day,"days/20261204.json":day,"days/20261203.json":{...day,D:"20261203",status:"BACKTEST"},"days/20261202.json":{D:"20261202",status:"EMPTY",rows:[]},"days/20261201.json":{D:"20261201",status:"DATA_PENDING",rows:[]},"days/20261130.json":{...day,D:"20261130",rows:[row(1,3)]},"history.json":{dates:["20261204","20261203","20261202","20261201","20261130"]},"ledger.json":{as_of:"20261204",accounts:Array.from({length:10},(_,i)=>({rank:i+1,initial_cash:100000,cash:100000,nav:null,return_pct:null,status:"CASH",realized_pnl:0,trades:[],history:[{date:"20261204",cash:100000,nav:null,status:"CASH"}]}))},"promotion.json":{as_of:"20261204",scope:"FORWARD_ONLY",by_rank:[{rank:1,signals:1,known:0,promoted:0,rate:null}]}};
function serve(req,res){let k=new URL(req.url,"http://localhost").pathname.replace(/^\//,"").replace(/^DC30\//,"")||"index.html";
 if(files.includes(k)){res.setHeader("Content-Type",{"index.html":"text/html; charset=utf-8","cascade.css":"text/css","cascade.js":"text/javascript"}[k]);res.end(fs.readFileSync(path.join(root,k)));}
 else if(k.startsWith("data/")&&Object.hasOwn(data,k.slice(5))){res.setHeader("Content-Type","application/json");res.end(JSON.stringify(data[k.slice(5)]));}
 else{res.statusCode=404;res.end();}}
(async()=>{const server=http.createServer(serve);await new Promise(r=>server.listen(0,"127.0.0.1",r));let browser;
try{const origin="http://127.0.0.1:"+server.address().port;browser=await chromium.launch({executablePath:process.env.CHROME_BIN||undefined,headless:true});
for(const width of [1280,375]){const page=await browser.newPage({viewport:{width,height:850}});const errors=[];page.on("pageerror",e=>errors.push(String(e)));await page.goto(origin);
const count=async(n)=>{await page.waitForFunction(n=>document.querySelectorAll("#rankBody tr").length===n,n);};await count(17);
const density=await page.locator("#rankBody tr").first().evaluate(tr=>{
  const rect=e=>e.getBoundingClientRect(), table=tr.closest("table"), scroll=table.parentElement;
  return {row:rect(tr).height,wrapper:scroll.clientWidth,table:rect(table).width,stock:rect(tr.querySelector(".stock")).width,
          code:rect(tr.querySelector(".codeCol")).width,mobileCode:rect(tr.querySelector(".phoneCode")).width};
});
assert.ok(density.row<=(width<600?37:29),"compact row height "+JSON.stringify(density));
assert.ok(density.stock>0&&(width<600?density.mobileCode>0:density.code>0),"stock name and code remain visible");
assert.ok(density.table<=density.wrapper+1,"all ranking columns must fit");
assert.equal(await page.locator("#rowCount").isVisible(),false);
assert.equal(await page.locator("#rankBody tr").first().locator(".stock").innerText(),"股票1");await page.locator("#byProfit").click();assert.equal(await page.locator("#rankBody tr").first().locator(".stock").innerText(),"股票17");
await page.locator("#onlyTen").check();await count(10);assert.match(await page.locator("#rowCount").innerText(),/10/);await page.locator("#search").fill("TEST001");await count(0);await page.locator("#onlyTen").uncheck();await count(1);await page.locator("#search").fill("");await count(17);
await page.locator("#prev").click();await page.waitForFunction(()=>document.querySelector("#status").textContent==="历史回放");await page.locator("#next").click();await page.waitForFunction(()=>document.querySelector("#status").textContent==="正式前瞻");
for(const [d,part,test] of [["20261202","#rankEmpty","0 只"],["20261201","#rankEmpty","尚未齐备"],["20261130","#summaryTitle","校验失败"]]){await page.locator("#datePicker").selectOption(d);await page.waitForFunction(([s,t])=>document.querySelector(s).textContent.includes(t),[part,test]);await count(0);}
await page.locator("#refresh").click();await count(17);await page.locator("#accountBody button").nth(9).click();assert.equal(await page.locator("#slot").inputValue(),"10");
await page.locator("#historyTab").click();await page.locator("#month").selectOption("202612");assert.equal(await page.locator("#detailBody tr").count(),1);
assert.match(await page.locator("#detailBody").innerText(),/待核实/);assert.match(await page.locator("#statsNote").innerText(),/尚无可核验/);
assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true,"document overflow at "+width);assert.deepEqual(errors,[]);await page.close(); console.log("PASS ranking, historical states, ledger, missing statistics, viewport "+width);}
const p=await browser.newPage();let rawMode="good",hits=0;
await p.route("https://njedu2023-prog.github.io/DC30/**",async route=>{const u=new URL(route.request().url());const r=await fetch(origin+u.pathname.replace("/DC30",""));await route.fulfill({status:r.status,contentType:r.headers.get("content-type"),body:await r.text()});});
await p.route("https://raw.githubusercontent.com/njedu2023-prog/DC30/main/docs/data/**",async route=>{hits++;const k=new URL(route.request().url()).pathname.split("/docs/data/")[1];if(rawMode==="fail"){await route.abort();return;}const v=(rawMode==="bad"&&k==="latest.json")?{...day,status:"INVALID"}:data[k];await route.fulfill({json:v});});
await p.goto("https://njedu2023-prog.github.io/DC30/");await p.locator("#rankBody tr").first().waitFor();assert.ok(hits>0);
rawMode="fail";await p.locator("#refresh").click();await p.waitForFunction(()=>!document.querySelector("#transport").hidden&&document.querySelectorAll("#rankBody tr").length===17);
rawMode="bad";await p.locator("#refresh").click();await p.waitForFunction(()=>document.querySelector("#summaryTitle").textContent.includes("校验失败"));assert.equal(await p.locator("#rankBody tr").count(),0);console.log("PASS latest-main fallback and corruption fail-closed");await p.close();
if(fs.existsSync(path.join(root,"data","latest.json"))){
 const q=await browser.newPage({viewport:{width:1200,height:900}});const snap=JSON.parse(fs.readFileSync(path.join(root,"data","latest.json"),"utf8"));
 await q.route(origin+"/data/**",async route=>{const rel=new URL(route.request().url()).pathname.slice(1); const f=path.join(root,rel);await route.fulfill(fs.existsSync(f)?{body:fs.readFileSync(f),contentType:"application/json"}:{status:404});});
 await q.goto(origin); await q.waitForFunction(d=>document.querySelector("#D").textContent===d,snap.D.slice(0,4)+"-"+snap.D.slice(4,6)+"-"+snap.D.slice(6));await q.locator("#accountBody button").last().waitFor();
 assert.equal(await q.locator("#rankBody tr").count(),snap.rows.length);assert.equal(await q.locator("#accountBody button").count(),10);await q.locator("#byProfit").click();
 if(snap.rows.length){assert.equal(await q.locator("#rankBody tr").first().locator(".ticker").innerText(),snap.rows.find(r=>r.profit_rank===1).code);}
 await q.locator("#accountBody button").last().click();await q.locator("#historyTab").click();const book=JSON.parse(fs.readFileSync(path.join(root,"data","ledger.json"),"utf8"));
 assert.equal(await q.locator("#detailBody tr").count(),book.accounts[9].history.length);await q.close();console.log("PASS actual bundle "+snap.D+" "+snap.rows.length+" ranked, 10 independent accounts");}
}finally{if(browser)await browser.close();await new Promise(r=>server.close(r));}})().catch(e=>{console.error(e);process.exitCode=1;});
