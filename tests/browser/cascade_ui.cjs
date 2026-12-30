/* Optional dev smoke test: PLAYWRIGHT_MODULE=... CHROME_BIN=... node tests/browser/cascade_ui.cjs */
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||"playwright-core");
const fs=require("node:fs"),path=require("node:path"),http=require("node:http"),assert=require("node:assert/strict");
const root=path.resolve(__dirname,"../../docs");const assetTypes={".html":"text/html; charset=utf-8",".css":"text/css",".js":"text/javascript"};
const row=(i,n)=>({name:"股票"+i,code:"600"+String(i).padStart(3,"0")+".SH",promotion_rank:i,profit_rank:n-i+1,promotion_probability:1/(i+1),profit_score:(8-i)/100});
const day={D:"20261204",T:"20261207",U:"20261208",exit_clock:"13:01",status:"READY",model_version:"test",upstream_sha:"a".repeat(40),rows:Array.from({length:17},(_,i)=>row(i+1,17))};
const historyDay={...day,D:"20261126",T:"20261127",U:"20261130",status:"BACKTEST"};
const data={"days/20261126.json":historyDay,"latest.json":day,"days/20261204.json":day,"days/20261203.json":{...day,D:"20261203",status:"BACKTEST"},"days/20261202.json":{D:"20261202",status:"EMPTY",rows:[]},"days/20261201.json":{D:"20261201",status:"DATA_PENDING",rows:[]},"days/20261130.json":{...day,D:"20261130",rows:[row(1,3)]},"history.json":{dates:["20261204","20261203","20261202","20261201","20261130","20261126"]},"ledger.json":{as_of:"20261204",accounts:Array.from({length:10},(_,i)=>({rank:i+1,initial_cash:100000,cash:100000,nav:null,return_pct:null,status:"CASH",realized_pnl:0,trades:[],history:[{date:"20261204",cash:100000,nav:null,status:"CASH"}]}))},"promotion.json":{as_of:"20261204",scope:"FORWARD_ONLY",by_rank:[{rank:1,signals:1,known:0,promoted:0,rate:null}]}};
// 600001.SH is profit rank 17; an executable return outside the top ten still belongs on both lists.
const outcomes=["SETTLED","NO_FILL","DEFERRED","ENTRY_UNKNOWN","EXIT_UNKNOWN","CALENDAR_PENDING","SETTLED","SETTLED"];
const exitReport=(cohort,settled)=>({D:cohort.D,T:cohort.T,U:cohort.U,as_of:"20261204",exit_clock:"13:01",round_trip_cost:.0045,
 rows:cohort.rows.map(({code},i)=>{
  const status=settled?([12,13].includes(i)?"SETTLED":outcomes[i]||"EXIT_UNKNOWN"):"PENDING";
  const net_return=status==="SETTLED"?(i===0?.0255:i===6?-.0145:i===12?.08:i===13?-.11:0):null;
  return {code,status,net_return};
 }).reverse()});
data["exits/"+day.D+".json"]=exitReport(day,false);
data["exits/"+historyDay.D+".json"]=exitReport(historyDay,true);
data["t-close/"+historyDay.D+".json"]={D:historyDay.D,T:historyDay.T,as_of:historyDay.T,status:"OBSERVED",upstream_sha:"1".repeat(40),source_blob:"2".repeat(40),
 changes:Object.fromEntries(historyDay.rows.map((r,i)=>[r.code,({0:.10,1:-.08,2:0,12:.13,13:-.15})[i]??null]))};
data["promotion.json"].daily=[{D:day.D,observations:[{code:day.rows[8].code,promoted:true},{code:day.rows[9].code,promoted:false}]}];
async function verifyPromotionColor(page){
 const badge=page.locator(".resultCol .truthBadge.final");
 await badge.waitFor();
 assert.equal(await badge.innerText(),"已封二板");
 assert.deepEqual(await badge.evaluate(b=>[getComputedStyle(b).color,getComputedStyle(b).backgroundColor,getComputedStyle(b).borderTopColor]),
   ["rgb(180, 35, 24)","rgb(255, 241, 240)","rgb(229, 161, 156)"]);
 assert.notEqual(await page.locator(".resultCol .truthBadge.neutral").first().evaluate(b=>getComputedStyle(b).color),"rgb(180, 35, 24)");
}
async function waitForRows(page, expected) {
  await page.waitForFunction(n => document.querySelectorAll("#rankBody tr").length === n, expected);
}

async function showFullPool(page, count) {
  const more = page.locator("#toggleAll");
  if (count > 10) {
    await more.waitFor();
    if (await more.getAttribute("aria-expanded") === "false") await more.click();
    assert.equal(await more.getAttribute("aria-expanded"), "true");
  }
  await waitForRows(page, count);
}

const tickerOf = row => row.locator(".ticker:visible, .inlineCode:visible").first().innerText();

async function verifyNameBadges(page) {
  const rows = await page.locator("#rankBody tr").evaluateAll(items => items.map(tr => ({
    name: tr.querySelector(".stock").textContent,
    nameCell: tr.querySelector(".nameCol").textContent,
    flames: [...tr.querySelectorAll(".stock + .dualTopTen")].map(n=>n.textContent),
    tags: [...tr.querySelectorAll(".nameCol .rankBadge")].map(tag => tag.textContent),
    profitRank: tr.querySelector(".rankCol .profitBadge").textContent
  })));
  for (const actual of rows) {
    const expected = day.rows.find(r => r.name === actual.name);
    assert.ok(expected);
    assert.doesNotMatch(actual.nameCell, /盈\s*[12]/);
    assert.deepEqual(actual.tags, []);
    assert.deepEqual(actual.flames, expected.profit_rank<=10&&expected.promotion_rank<=10?["🔥"]:[]);
    assert.equal(actual.profitRank, String(expected.profit_rank));
  }
}

// Match an outcome to its ticker, never its position in either ranking.
async function lastCell(page,code,expected){
 const c=page.locator("#rankBody tr").filter({has:page.getByText(code,{exact:true})}).locator("td").last();
 await c.filter({hasText:expected}).waitFor();assert.match((await c.innerText()).trim(),expected);
 return c;
}
async function verifyExitColumn(page){
 const byCode=i=>historyDay.rows[i-1].code;
 const h=page.locator("#rankTable thead th").last();
 assert.ok(await h.isVisible());assert.match(await h.innerText(),/T\+1/);
 await showFullPool(page, day.rows.length);
 await lastCell(page,byCode(1),/^2026-12-08$/);
 assert.equal(await page.locator("#exitShares button:visible").count(),0);
 assert.match(await page.locator("#exitShares").innerText(),/待退出/);
 assert.equal(await page.locator("#closeShares + #closeDate").innerText(),"2026-12-07");
 assert.equal(await page.locator("#exitShares + #exitDate").innerText(),"2026-12-08");
 await page.locator("#datePicker").selectOption(historyDay.D);
 await waitForRows(page, 10);
 for(const [metric,indices] of [["close",[13,1,3,2,14]],["exit",[13,1,8,7,14]]]){
   const box=page.locator("#"+metric+"Shares");
   await box.locator(".up").waitFor();
   assert.equal(await page.locator("#"+metric+"Shares + #"+metric+"Date").innerText(),metric==="close"?"2026-11-27":"2026-11-30");
   assert.deepEqual(await box.locator("button").allInnerTexts(),["+11.76%","-11.76%"]);
   assert.ok(await box.evaluate(b=>b.nextElementSibling.getBoundingClientRect().top>=b.getBoundingClientRect().bottom-1));
   const column=metric==="close"?"tCloseCol":"exitCol";
   assert.ok(await page.locator("#rankTable ."+column).evaluateAll(cells=>
     cells.length>1 && cells.every(cell=>getComputedStyle(cell).textAlign==="left")));
   assert.match(await box.getAttribute("title"),/全名单 17 只.*持平 1/);
   if(metric==="exit")assert.match(await box.getAttribute("title"),/未成交 1.*到期受限 1/);
   assert.equal(await page.locator("#rankBody tr").count(),10);
   for(const [cls,order] of [["up",indices],["down",indices.slice().reverse()]]){
     const button=box.locator("."+cls);
     const decoration=()=>button.evaluate(b=>getComputedStyle(b).textDecorationLine);
     await button.hover();assert.equal(await decoration(),"none");
     await button.focus();await button.press("Enter");await page.mouse.move(0,0);
     assert.equal(await decoration(),"none");
     await waitForRows(page,17);
     assert.equal(await page.locator("#toggleAll").getAttribute("aria-expanded"),"true");
     assert.equal(await button.getAttribute("aria-pressed"),"true");
     assert.equal(await box.locator("..").getAttribute("aria-sort"),cls==="up"?"descending":"ascending");
     const shown=await page.locator("#rankBody .ticker").allTextContents();
     assert.deepEqual(shown.slice(0,5),order.map(byCode));assert.equal(new Set(shown).size,17);
     assert.equal(await page.locator("#rankBody tr").first().locator(".profitBadge").textContent(),String(18-order[0]));
     assert.deepEqual(await button.evaluate(b=>[getComputedStyle(b).color,Number(getComputedStyle(b).fontWeight)>=700]),
       [cls==="up"?"rgb(180, 35, 24)":"rgb(22, 114, 72)",true]);
   }
   await page.locator("#toggleAll").click();await waitForRows(page,10);
   assert.equal(await page.locator("#byProfit").getAttribute("aria-pressed"),"true");
 }
 await showFullPool(page, historyDay.rows.length);
 await lastCell(page,byCode(1),/^\+2\.55%$/);
 assert.equal(await page.locator("#rankBody tr td.exitCol:last-child").count(),historyDay.rows.length);
 assert.equal(await page.locator("#rankTable th.resultCol + th.tCloseCol > span").first().innerText(),"T 日涨跌");
 assert.ok(await page.locator("#rankBody td.tCloseCol").evaluateAll(cells=>cells.every(c=>(Number(getComputedStyle(c).fontWeight)>=700)===c.textContent.endsWith("%"))));
 for(const [idx,label] of [[1,"+10.00%"],[2,"-8.00%"],[3,"0.00%"],[4,"待核验"]]){
   const row=page.locator("#rankBody tr").filter({has:page.getByText(byCode(idx),{exact:true})});
   await row.locator("td.resultCol + td.tCloseCol").filter({hasText:label}).waitFor();
   assert.equal(await row.locator("td.tCloseCol").innerText(),label);
 }
 for(const [i,expected] of [[2,/^未成交$/],[3,/^到期受限$/],[4,/^买入待核$/],[5,/^退出待核$/],[6,/^日期待核$/],[7,/^-1\.45%$/],[8,/^\+?0\.00%$/]])
   await lastCell(page,byCode(i),expected);
 await page.locator("#byPromo").click();
 assert.equal(await tickerOf(page.locator("#rankBody tr").first()),byCode(1));
 assert.match(await page.locator("#rankBody tr").first().locator("td").last().innerText(),/^\+2\.55%$/);
 await page.locator("#byProfit").click();
 await waitForRows(page,10);
 await showFullPool(page,historyDay.rows.length);
 assert.equal(await tickerOf(page.locator("#rankBody tr").last()),byCode(1));
 await lastCell(page,byCode(1),/^\+2\.55%$/);
 await page.locator("#datePicker").selectOption("20261203"); // deliberately missing exits file
 await showFullPool(page,day.rows.length);
 await lastCell(page,byCode(1),/^待核验$/);
 await page.locator("#datePicker").selectOption(day.D);await showFullPool(page,day.rows.length);await lastCell(page,byCode(1),/^2026-12-08$/);
}
// Hold the old report until the trader switches dates, then ensure it cannot repaint the new cohort.
async function staleExitResponse(page){
 const pattern="**/data/exits/"+historyDay.D+".json*";let send,started;
 const pending=new Promise(r=>started=r),release=new Promise(r=>send=r);
 await page.route(pattern,async route=>{started();await release;await route.fulfill({json:data["exits/"+historyDay.D+".json"]});});
 try{
   await page.locator("#datePicker").selectOption(historyDay.D);await Promise.race([pending,page.waitForTimeout(5000).then(()=>{throw Error("historical exit report not requested");})]);
   await page.locator("#datePicker").selectOption(day.D);await page.waitForFunction(()=>document.querySelector("#status").textContent==="正式前瞻");
   const response=page.waitForResponse(r=>new URL(r.url()).pathname.endsWith("/"+historyDay.D+".json")&&r.url().includes("/exits/"));
   send();await (await response).finished();await page.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))));
   assert.doesNotMatch(await page.locator("#rankBody tr td:last-child").allInnerTexts().then(x=>x.join(" ")),/%/);
 }finally{send();await page.unroute(pattern);}
}
function serve(req,res){let k=new URL(req.url,"http://localhost").pathname.replace(/^\//,"").replace(/^DC30\//,"")||"index.html";
 if(/^[a-zA-Z0-9_-]+\.(?:html|css|js)$/.test(k)&&fs.existsSync(path.join(root,k))){res.setHeader("Content-Type",assetTypes[path.extname(k)]);res.end(fs.readFileSync(path.join(root,k)));}
 else if(k.startsWith("data/")&&Object.hasOwn(data,k.slice(5))){res.setHeader("Content-Type","application/json");res.end(JSON.stringify(data[k.slice(5)]));}
 else{res.statusCode=404;res.end();}}
(async()=>{const server=http.createServer(serve);await new Promise(r=>server.listen(0,"127.0.0.1",r));let browser;
try{const origin="http://127.0.0.1:"+server.address().port;browser=await chromium.launch({executablePath:process.env.CHROME_BIN||undefined,headless:true});
for(const width of [1550,1280,375]){const page=await browser.newPage({viewport:{width,height:850}});const errors=[],requests=[];page.setDefaultTimeout(7000);page.on("request",r=>requests.push(new URL(r.url()).pathname));page.on("pageerror",e=>errors.push(String(e)));await page.goto(origin);
const count=n=>waitForRows(page,n);await count(10);
const density=await page.locator("#rankBody tr").first().evaluate(tr=>{
  const rect=e=>e.getBoundingClientRect(), table=tr.closest("table"), scroll=table.parentElement;
  const name=tr.querySelector(".stock"),code=[...tr.querySelectorAll(".ticker, .inlineCode")].find(e=>rect(e).width>0),n=rect(name),c=rect(code);
  return {row:rect(tr).height,wrapper:scroll.clientWidth,table:rect(table).width,nameWidth:n.width,codeWidth:c.width,
          codeFirst:c.right<=n.left+1,sameLine:Math.abs((c.top+c.bottom-n.top-n.bottom)/2)<=2};
});
assert.ok(Math.abs(density.row-(width<=1100?50:38))<=1,"reference row height "+JSON.stringify(density));
assert.ok(density.nameWidth>0&&density.codeWidth>0&&density.codeFirst&&density.sameLine,"stock code must precede name on the same line "+JSON.stringify(density));
if(width>600)assert.ok(density.table<=density.wrapper+1,"all desktop ranking columns must fit");
else assert.ok(await page.locator("#rankTable").evaluate(t=>t.parentElement.clientWidth<=innerWidth&&
  (t.scrollWidth<=t.parentElement.clientWidth+1||getComputedStyle(t.parentElement).overflowX==="auto")),
  "wide tables must scroll inside the phone viewport");
const outcomeGaps=await page.locator("#rankTable thead tr, #rankBody tr:first-child").evaluateAll(rows=>rows.map(tr=>{
  const result=tr.querySelector(".resultCol"),change=tr.querySelector(".tCloseCol");
  const edges=cell=>{const range=new Range();range.selectNodeContents(cell);
    return [...range.getClientRects()].filter(r=>r.width&&r.height);};
  return Math.min(...edges(change).map(r=>r.left))-Math.max(...edges(result).map(r=>r.right));
}));
assert.ok(outcomeGaps.length===2 && outcomeGaps.every(g=>g>=(width>1100?48:12)), "Outcome column gaps: "+outcomeGaps);
assert.equal(await page.locator("#toggleAll").getAttribute("aria-expanded"),"false");
const firstStock=()=>page.locator("#rankBody tr").first().locator(".stock").innerText();
assert.equal(await firstStock(),"股票17");assert.equal(await page.locator("#byProfit").getAttribute("aria-pressed"),"true");
assert.ok(await page.locator("#byProfit").evaluate(el=>Boolean(el.compareDocumentPosition(document.getElementById("byPromo"))&Node.DOCUMENT_POSITION_FOLLOWING)));
assert.ok(await page.locator("#rankBody tr").first().evaluate(tr=>tr.querySelector(".rankCol .profitBadge").closest("td").cellIndex<tr.querySelector(".rankCol .promotionBadge").closest("td").cellIndex));
await verifyNameBadges(page);await verifyPromotionColor(page);
await page.locator("#byPromo").click();assert.equal(await firstStock(),"股票1");
await showFullPool(page,day.rows.length);await verifyNameBadges(page);await verifyPromotionColor(page);
await page.locator("#byProfit").click();assert.equal(await firstStock(),"股票17");
await page.reload();await count(10);assert.equal(await firstStock(),"股票17");assert.equal(await page.locator("#byProfit").getAttribute("aria-pressed"),"true");
await showFullPool(page,17);
await page.locator("#toggleAll").click();await count(10);
await showFullPool(page,17);
await page.locator("#prev").click();await page.waitForFunction(()=>document.querySelector("#status").textContent==="历史回放");await page.locator("#next").click();await page.waitForFunction(()=>document.querySelector("#status").textContent==="正式前瞻");
for(const [d,part,test] of [["20261202","#rankEmpty","0 只"],["20261201","#rankEmpty","尚未齐备"],["20261130","#summaryTitle","校验失败"]]){await page.locator("#datePicker").selectOption(d);await page.waitForFunction(([s,t])=>document.querySelector(s).textContent.includes(t),[part,test]);await count(0);}
await page.locator("#refresh").click();await count(10);await verifyExitColumn(page);
assert.equal(await page.locator("#accounts,#ledger,#accountBody,#detailBody").count(),0);
assert.ok(!requests.some(x=>x.endsWith("/ledger.json")),"home must not load paper accounts");
assert.equal(await page.locator("#promotionStats,#statsBody,#statsNote").count(),0);
const fits=async()=>assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true,"document overflow at "+width);
await fits();await page.locator(".workspace a[href$='accounts.html']").click();
await page.locator("#accountBody a").nth(9).waitFor();await fits();
assert.equal(await page.locator("#ledger,#rankings").count(),0);assert.equal(await page.locator("#accountBody tr").count(),10);
assert.equal(await page.locator("#accountBody tr td:nth-child(2)").allInnerTexts().then(xs=>xs.join(",")),Array(10).fill("0").join(","));
assert.match(await page.locator("#accountPeriod").innerText(),/尚无已平仓交易.*合计已平仓 0 笔/);
const accountHeight=await page.locator("#accountBody tr").first().evaluate(x=>x.getBoundingClientRect().height);
assert.ok(accountHeight>=32 && accountHeight<=48,"readable account row "+accountHeight);
for(let i=1;i<=10;i++)assert.equal(new URL(await page.locator("#accountBody a").nth(i-1).getAttribute("href"),origin).search,"?rank="+i);
await page.locator("#accountBody a").nth(8).click();await page.waitForFunction(()=>document.querySelector("#ledgerTitle")?.textContent.includes("盈9"));
const tabs=page.getByRole("tablist",{name:"选择模拟账户"}),tabAt=n=>tabs.getByRole("tab",{name:"盈"+n,exact:true});
assert.equal(await page.locator("#accounts,#rankings,select#slot").count(),0);
assert.deepEqual(await tabs.getByRole("tab").allTextContents(),Array.from({length:10},(_,i)=>"盈"+(i+1)));
async function checkRank(n){
 const tab=tabAt(n);assert.equal(new URL(page.url()).search,"?rank="+n);
 assert.equal(await tab.getAttribute("aria-selected"),"true");assert.equal(await tab.getAttribute("tabindex"),"0");
 assert.equal(await tabs.locator("[aria-selected=true]").count(),1);
 assert.equal(await page.getByRole("tabpanel").getAttribute("aria-labelledby"),await tab.getAttribute("id"));
 assert.equal(await page.locator("#ledgerTitle").innerText(),"盈"+n+" · 模拟账本");
}
await checkRank(9);
for(let n=1;n<=10;n++){await tabAt(n).click();await checkRank(n);}
const strip=await tabs.evaluate(x=>({ys:[...x.children].map(b=>b.offsetTop),width:x.clientWidth,total:x.scrollWidth,left:x.scrollLeft}));
assert.ok(strip.ys.every(y=>strip.ys[0]===y));
if(width<=375)assert.ok(strip.total>strip.width && strip.left>0);
await tabAt(10).press("ArrowRight");await checkRank(1);
await tabAt(1).press("ArrowLeft");await checkRank(10);
await tabAt(10).press("Home");await checkRank(1);await tabAt(1).press("End");await checkRank(10);
await page.goBack();await checkRank(1);await page.goForward();await checkRank(10);
await fits();
await page.locator("#historyTab").click();await page.locator("#month").selectOption("202612");assert.equal(await page.locator("#detailBody tr").count(),1);
assert.match(await page.locator("#detailBody").innerText(),/待核实/);await page.locator("#tradeTab").click();assert.match(await page.locator("#detailNote").innerText(),/交易记录/);await fits();
assert.deepEqual(errors,[]);await page.close();console.log("PASS split pages, ranking, paper account links, ledger controls at "+width+"px; ranking/overview heights "+density.row+"/"+accountHeight+"px");}
// The score and minute coverage must follow the frozen list on date changes.
const sd=await browser.newPage();sd.setDefaultTimeout(7000);
const candidate={...day,D:"20261214",T:"20261215",U:"20261216",exit_clock:"10:19",model_version:"SD01",sd01_minute_count:16,
 rows:day.rows.map((r,i)=>({...r,sd01_t:r.profit_score+.0045,sd01_night:.01,sd01_morning:-.01,sd01_minute_available:i!==16}))};
await sd.route("**/data/latest.json*",r=>r.fulfill({json:candidate}));
await sd.goto(origin);await waitForRows(sd,10);
assert.match(await sd.locator("#rankModel").innerText(),/SD01.*分钟覆盖 16\/17/);
assert.match(await sd.locator("#mxNotes").innerText(),/MX04-S.*2026-12-30.*SD01/);
assert.match(await sd.locator("#rankBody td.estimatedProfit").first().getAttribute("title"),/隔夜 .*10:19 .*D 日分钟输入缺失/);
await sd.locator("#datePicker").selectOption(day.D);
await sd.locator("#rankModel").filter({hasText:"test"}).waitFor();
assert.doesNotMatch(await sd.locator("#rankModel").innerText(),/SD01|分钟覆盖/);
await sd.close();console.log("PASS SD01 forecast and legacy list isolation");
const roles=["稳健席","综合席","大赢家席"];
const mxDay={...candidate,D:"20261230",T:"20261231",U:"20270104",model_version:"MX04-S",
 rows:candidate.rows.map(r=>({...r,mx04s_role:roles[r.profit_rank-1]||null,mx04s_c_rank:r.profit_rank,
   mx04s_score_source:r.profit_rank<=6?"MX02-C":"SD01",sd01_profit_rank:r.promotion_rank,sd01_profit_score:r.profit_score}))};
for(const width of [1280,375]){
 const mx=await browser.newPage({viewport:{width,height:780}});mx.setDefaultTimeout(7000);
 await mx.route("**/data/latest.json*",r=>r.fulfill({json:mxDay}));
 await mx.goto(origin);await waitForRows(mx,10);
 assert.match(await mx.locator("#rankModel").innerText(),/MX04-S.*三席分工/);
 assert.match(await mx.locator("#mxNotes").innerText(),/盈1 稳健席.*参考分/);
 assert.match(await mx.locator("#profitHeading").textContent(),/参考分/);
 assert.deepEqual(await mx.locator("#rankBody .mxRole").allTextContents(),roles);
 assert.match(await mx.locator("#rankBody td.estimatedProfit").first().getAttribute("title"),/MX02-C.*SD01 对照/);
 await showFullPool(mx,17);
 assert.deepEqual(await mx.locator("#rankBody .profitBadge").allTextContents(),Array.from({length:17},(_,i)=>String(i+1)));
 assert.ok(await mx.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
 const [out]=await Promise.all([mx.waitForEvent("download"),mx.locator("#downloadRows").click()]);
 const csv=fs.readFileSync(await out.path(),"utf8");
 assert.match(csv,/参考分来源.*SD01 对照名次/);assert.match(csv,/"MX04-S","稳健席","MX02-C"/);
 await mx.locator("#byPromo").click();await showFullPool(mx,17);
 assert.deepEqual(await mx.locator("#rankBody .mxRole").allTextContents(),roles.slice().reverse());
 await mx.locator("#datePicker").selectOption(day.D);
 await mx.locator("#rankModel").filter({hasText:"test"}).waitFor();
 assert.equal(await mx.locator("#mxNotes").isVisible(),false);
 assert.match(await mx.locator("#profitHeading").textContent(),/预计净收益/);
 assert.equal(await mx.locator("#rankBody .mxRole").count(),0);
 await mx.close();
}
console.log("PASS MX04-S roles, complete pool, score source, CSV export and version switch");
const race=await browser.newPage();race.setDefaultTimeout(7000);await race.goto(origin);
await race.locator("#datePicker option[value='"+historyDay.D+"']").waitFor({state:"attached"});
await staleExitResponse(race);
const tamperPattern="**/data/exits/"+historyDay.D+".json*",goodReport=data["exits/"+historyDay.D+".json"];
for(const altered of [{...goodReport,D:day.D},{...goodReport,round_trip_cost:0},{...goodReport,as_of:historyDay.T}]){
 await race.route(tamperPattern,r=>r.fulfill({json:altered}));
 await race.locator("#datePicker").selectOption(historyDay.D);await showFullPool(race,17);await lastCell(race,historyDay.rows[0].code,/^待核验$/);
 assert.equal(await race.locator("#rankBody tr").count(),historyDay.rows.length);
 await race.locator("#datePicker").selectOption(day.D);await showFullPool(race,17);await lastCell(race,day.rows[0].code,/^2026-12-08$/);
 await race.unroute(tamperPattern);
}
await race.close();console.log("PASS full-pool after-cost outcomes, each settlement state, missing/mismatched report and delayed old response");
const legacy=await browser.newPage();legacy.setDefaultTimeout(7000);
for(const [from,to] of [["/#accounts","/accounts.html"],["/#ledger","/ledger.html"],["/?view=paper-account&rank=9","/ledger.html?rank=9"]]){
 await legacy.goto(origin+from);await legacy.waitForURL(origin+to);
}
await legacy.route("**/data/ledger.json*",r=>r.fulfill({json:{accounts:[]}}));
await legacy.goto(origin+"/accounts.html");await legacy.waitForFunction(()=>document.querySelector("#accountsNote")?.textContent.includes("暂不能核验"));assert.equal(await legacy.locator("#accountBody tr").count(),0);
await legacy.goto(origin+"/ledger.html?rank=9");await legacy.waitForFunction(()=>document.querySelector("#slotSummary")?.textContent.includes("暂不能核验"));assert.equal(await legacy.locator("#detailBody tr").count(),0);
await legacy.close();console.log("PASS old links and invalid paper data");
const p=await browser.newPage();let rawMode="good",hits=0;
await p.route("https://njedu2023-prog.github.io/DC30/**",async route=>{const u=new URL(route.request().url());const r=await fetch(origin+u.pathname.replace("/DC30",""));await route.fulfill({status:r.status,contentType:r.headers.get("content-type"),body:await r.text()});});
await p.route("https://raw.githubusercontent.com/njedu2023-prog/DC30/main/docs/data/**",async route=>{hits++;const k=new URL(route.request().url()).pathname.split("/docs/data/")[1];if(rawMode==="fail"){await route.abort();return;}const v=(rawMode==="bad"&&k==="latest.json")?{...day,status:"INVALID"}:data[k];if(v===undefined){await route.fulfill({status:404,body:""});return;}await route.fulfill({json:v});});
await p.goto("https://njedu2023-prog.github.io/DC30/");await p.locator("#rankBody tr").first().waitFor();assert.ok(hits>0);
rawMode="fail";await p.locator("#refresh").click();await p.waitForFunction(()=>!document.querySelector("#transport").hidden&&document.querySelectorAll("#rankBody tr").length===10);
rawMode="bad";await p.locator("#refresh").click();await p.waitForFunction(()=>document.querySelector("#summaryTitle").textContent.includes("校验失败"));assert.equal(await p.locator("#rankBody tr").count(),0);console.log("PASS latest-main fallback and corruption fail-closed");await p.close();
if(fs.existsSync(path.join(root,"data","latest.json"))){
 const q=await browser.newPage({viewport:{width:1200,height:900}});const snap=JSON.parse(fs.readFileSync(path.join(root,"data","latest.json"),"utf8"));
 await q.route(origin+"/data/**",async route=>{const rel=new URL(route.request().url()).pathname.slice(1); const f=path.join(root,rel);await route.fulfill(fs.existsSync(f)?{body:fs.readFileSync(f),contentType:"application/json"}:{status:404});});
 await q.goto(origin); await q.waitForFunction(d=>document.querySelector("#D").textContent===d,snap.D.slice(0,4)+"-"+snap.D.slice(4,6)+"-"+snap.D.slice(6));
 await waitForRows(q,Math.min(10,snap.rows.length));await showFullPool(q,snap.rows.length);assert.equal(await q.locator("#accountBody,#detailBody").count(),0);await q.locator("#byProfit").click();
 if(snap.rows.length){assert.equal(await tickerOf(q.locator("#rankBody tr").first()),snap.rows.find(r=>r.profit_rank===1).code);}
 await q.locator("#modelLink").click(); await q.locator("#asof").filter({hasText:"统计截至"}).waitFor();
 assert.ok(await q.locator("#profitMetrics tr").count()>0);
 assert.ok(await q.locator("#versions tr").count()>=2);
 assert.match(await q.locator("#profitFit").innerText(),/MX04-S.*三席/);
 assert.equal(await q.locator(".archive details[open]").count(),0);
 const profile=JSON.parse(fs.readFileSync(path.join(root,"data","model-profile.json"),"utf8"));
 assert.equal(profile.model.deployed_profit_release.id,"MX04-S");
 assert.match(await q.locator("#versions .activeModel").textContent(),/MX04-S.*当前出榜模型/);
 const ev=profile.evidence.find(z=>z.scope==="forward"&&z.version==="MX04-S");
 if(!ev)assert.equal(await q.locator("#profitValue").innerText(),"暂无样本");
 if(ev){assert.equal(await q.locator("#profitValue").innerText(),ev.mean==null?"待核验":(ev.mean>0?"+":"")+(ev.mean*100).toFixed(2)+"%");
  assert.equal(await q.locator("#promoValue").innerText(),ev.promo10_known?(ev.promo10_hits/ev.promo10_known*100).toFixed(2)+"%":"待核验");}
 await q.locator("#fitArchive summary").click();assert.match(await q.locator("#profitFacts").innerText(),/稳健席[\s\S]+10:19[\s\S]+标签截止[\s\S]+2026-09-30/);
 await q.locator("#fitArchive summary").click();await q.locator("#sourceArchive summary").click();
 await q.locator("#selected").filter({hasText:snap.model_version}).waitFor();
 await q.goto(origin+"/?d="+snap.D+"#method");await q.waitForURL("**/models.html?d="+snap.D);
 await q.locator("#back").click();await waitForRows(q,Math.min(10,snap.rows.length));
 await q.locator(".workspace a[href$='accounts.html']").click();await q.locator("#accountBody a").last().waitFor();assert.equal(await q.locator("#accountBody a").count(),10);
 const snapshot=JSON.parse(fs.readFileSync(path.join(root,"data","ledger.json"),"utf8"));
 const closed=snapshot.accounts.flatMap(a=>a.trades.filter(t=>t.status==="CLOSED"));
 const firstD=snapshot.accounts.flatMap(a=>a.trades.map(t=>t.D)).sort()[0];
 const last=closed.map(t=>t.sell_date+" "+t.sell_time).sort().at(-1);
 const iso=s=>s.slice(0,4)+"-"+s.slice(4,6)+"-"+s.slice(6);
 const summary=await q.locator("#accountPeriod").innerText();
 if(firstD)assert.ok(summary.includes(iso(firstD)));
 if(last)assert.ok(summary.includes(iso(last)));
 assert.ok(summary.includes("合计已平仓 "+closed.length+" 笔"));
 assert.deepEqual(await q.locator("#accountBody tr td:nth-child(2)").allInnerTexts(),snapshot.accounts.map(a=>String(a.closed_count)));
 await q.locator("#accountBody a").last().click();await q.waitForFunction(()=>document.querySelector("#ledgerTitle")?.textContent.includes("盈10")&&document.querySelector("#slotSummary")?.textContent.includes("概览统计"));await q.locator("#historyTab").click();const book=JSON.parse(fs.readFileSync(path.join(root,"data","ledger.json"),"utf8"));
 assert.equal(await q.locator("#detailBody tr").count(),book.accounts[9].history.length);await q.close();console.log("PASS actual bundle "+snap.D+" "+snap.rows.length+" ranked, 10 independent accounts");}
}finally{if(browser)await browser.close();await new Promise(r=>server.close(r));}})().catch(e=>{console.error(e);process.exitCode=1;});
