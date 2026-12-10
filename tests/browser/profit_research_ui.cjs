// Run with PLAYWRIGHT_MODULE and CHROME_BIN as in tests/browser/cascade_ui.cjs.
// Uses a project-prefixed static server so relative links match GitHub Pages.
'use strict';
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright-core');
const crypto=require('node:crypto');
const http=require('node:http'),path=require('node:path'),fs=require('node:fs'),assert=require('node:assert/strict');
const docs=path.resolve(__dirname,'../../docs'), routePath='/DC30/outputs/decision/profit_research/';
const rootData='data/profit-research.json';
const mime={'.css':'text/css','.html':'text/html; charset=utf-8','.js':'text/javascript','.json':'application/json'};
function serve(req,res){
  const u=new URL(req.url,'http://localhost');let key=decodeURIComponent(u.pathname).replace(/^\/DC30\//,'');
  if(key.endsWith('/')||!key)key+='index.html';
  const f=path.resolve(docs,key);
  if(!f.startsWith(docs+path.sep)||!fs.existsSync(f)||!fs.statSync(f).isFile()){res.writeHead(404).end();return}
  res.setHeader('Content-Type',mime[path.extname(f)]||'application/octet-stream');
  fs.createReadStream(f).pipe(res);
}
async function download(page) {
  const [d]=await Promise.all([page.waitForEvent('download'),page.locator('#exportJson').click()]);
  assert.match(d.suggestedFilename(),/\.json$/);
  const stream=await d.createReadStream();const parts=[];for await(const chunk of stream)parts.push(chunk);
  return JSON.parse(Buffer.concat(parts).toString('utf8'));
}
function makeFixture(base) {
  const candidate=(code,rank,settle,ret,baseRow={})=>({...baseRow,code,name:'验证样本'+rank,profit_rank:rank,promotion_rank:13-rank,
    profit_score:(12-rank)*.001,promotion_probability:(12-rank)*.07,status:settle,net_return:ret,
    reason:settle==='SETTLED'?'VERIFIED_MINUTE_PROXY':'AWAITING_EXIT_DAY',buy_price:10,sell_price:ret==null?null:11,bar_end:ret==null?null:'13:02:00'});
  const sample=base.days.flatMap(d=>d.rows)[0]||{},bd=base.days[0]||{};
  const day=(D,T,U,status,rows)=>({...bd,D,T,U,status,forward:status==='READY',model_version:base.model.id,rows:rows.length===1?rows.map(r=>({...r,promotion_rank:1})):rows});
  const a=Array.from({length:12},(_,i)=>candidate('600'+String(i+1).padStart(3,'0')+'.SH',i+1,(i===0||i===2)?'SETTLED':i===1?'NO_FILL':'PENDING',i===0?.0234:i===2?0:null,sample));
  return {...base,as_of:'20261222',days:[day('20261130','20261201','20261202','READY',[candidate('600101.SH',1,'SETTLED',-.01,sample)]),
    day('20261204','20261207','20261208','READY',[...a].reverse()),
    day('20261201','20261202','20261203','BACKTEST',[candidate('600999.SH',1,'SETTLED',-.18,sample)])]};
}
const compact=async page=>assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'overflow on viewport '+page.viewportSize().width);
async function launch() {
  const base=JSON.parse(fs.readFileSync(path.join(docs,rootData),'utf8')),sample=makeFixture(base);
  const archived=sample.days.shift(),archivePath='profit-research/202611.json';
  sample.archives=[{month:'202611',path:archivePath,day_count:1,row_count:1}];
  const archive={schema:'dc30.profit-research.month.v1',month:'202611',days:[archived]};
  const archiveText=JSON.stringify(archive)+'\n';sample.archives[0].sha256=crypto.createHash('sha256').update(archiveText).digest('hex');
  const allDays=base.days.concat(...(base.archives||[]).map(a=>JSON.parse(fs.readFileSync(path.resolve(docs,'data',a.path),'utf8')).days));
  const server=http.createServer(serve);await new Promise(r=>server.listen(0,'127.0.0.1',r));let browser;
  try{const origin='http://127.0.0.1:'+server.address().port,url=origin+routePath;
    browser=await chromium.launch({headless:true,...(process.env.CHROME_BIN?{executablePath:process.env.CHROME_BIN}:{})});
    for(const width of [1280,375]){
      const page=await browser.newPage({viewport:{width,height:830}}),errors=[];page.setDefaultTimeout(8000);page.on('pageerror',e=>errors.push(String(e)));
      await page.route('**/'+rootData+'*',r=>r.fulfill({json:sample}));await page.route('**/'+archivePath,r=>r.fulfill({body:archiveText,contentType:'application/json'}));await page.goto(url);
      const ranks=page.locator('#rankBody tr'), ev=page.locator('#evidenceBody tr');
      const sync=async ()=>page.waitForFunction(()=>document.querySelectorAll('#rankBody tr').length===10);
      await sync();await compact(page);
      assert.equal(await ranks.count(),10);
      const firstCells=await ranks.first().locator('td').allTextContents();
      assert.equal(firstCells[1].trim(),'2');assert.equal(firstCells[2].trim(),'2');assert.match(firstCells[3],/50(?:\.00)?%/);assert.match(firstCells[4],/0\.67%/);assert.match(firstCells[5],/0\.67%/);assert.match(firstCells[6],/-1\.00%/);
      const zero=await ranks.nth(2).locator('td').allTextContents();assert.equal(zero[2].trim(),'1');assert.match(zero[3],/^0(?:\.00)?%$/);
      assert.match(await page.locator('#modelInfo').innerText(),new RegExp(base.model.id));
      assert.ok((await page.locator('#featureList').innerText()).length>20);
      assert.equal(await page.locator('#metrics .metric').count(),5);
      assert.equal(await page.locator('#progress progress').count(),3);
      assert.match(await page.locator('#quality').innerText(),/尚未完整匹配/);
      await page.locator('details').filter({has:page.locator('#dayCoverage')}).locator('summary').click();
      await page.locator('#dayCoverage button').filter({hasText:'2026-11-30'}).click();
      assert.equal(await ev.count(),1);assert.match(await ev.first().innerText(),/600101/);
      assert.equal((await download(page)).evidence.length,1);
      await page.locator('#evidenceDay').selectOption('');
      assert.match(await ev.first().innerText(),/600001\.SH/);
      assert.match(await ev.first().innerText(),/2\.34%/);
      assert.doesNotMatch(await page.locator('#evidenceBody').innerText(),/600999/);
      const all=await download(page);assert.equal(all.comparison.days,1);assert.equal(all.comparison.difference,0);assert.equal(await page.locator("#sortingValue .aggregate span").filter({hasText:"超额"}).locator("b").innerText(),"0.00%");assert.equal(all.comparison.settled_only.days,2);assert.equal(all.ranks.length,10);assert.equal(all.evidence.length,13);
      for(let i=0;i<12;i++){assert.equal(all.evidence[i].code,sample.days.find(d=>d.D==='20261204').rows.find(r=>r.profit_rank===i+1).code)}
      await page.locator('#rankFilter').selectOption('12');assert.equal(await ev.count(),1);assert.match(await ev.first().innerText(),/600012\.SH/);
      assert.equal((await download(page)).evidence.length,1);
      await page.locator('#resetFilters').click();
      await page.locator('#rowStatus').selectOption('NO_FILL');assert.equal(await ev.count(),1);assert.match(await ev.first().innerText(),/600002\.SH/);
      await page.locator('#resetFilters').click();
      await page.locator('#query').fill('600001');assert.equal(await ev.count(),1);assert.match(await ev.first().innerText(),/验证样本1/);
      await page.locator('#resetFilters').click();
      await page.locator('#replay').click();await sync();
      assert.equal(await ev.count(),1);assert.match(await ev.first().innerText(),/600999\.SH/);assert.match(await ev.first().innerText(),/-18\.00%/);
      assert.equal((await download(page)).evidence.length,1);
      await page.locator('#forward').click();await page.locator('#latestMonth').click();
      const month=await download(page);assert.equal(month.evidence.length,12);
      await page.locator('#resetFilters').click();await page.locator('details.precise summary').click();await page.locator('#from').fill('2026-11-30');await page.locator('#to').fill('2026-11-30');
      const solo=await download(page);assert.equal(solo.evidence.length,1);assert.equal(solo.evidence[0].code,'600101.SH');
      await page.locator('#resetFilters').click();assert.equal((await download(page)).evidence.length,13);
      await compact(page);assert.deepEqual(errors,[]);await page.close();console.log('PASS evidence scope, ranking order, per-stock/status/rank/month/date filters, JSON download at '+width+'px');
    }
    const incomplete=await browser.newPage();await incomplete.route('**/'+rootData,r=>r.fulfill({json:sample}));await incomplete.route('**/'+archivePath,r=>r.fulfill({json:{...archive,days:[]}}));await incomplete.goto(url);await incomplete.locator('#rankBody tr').first().waitFor();assert.match(await incomplete.locator('#loadState').innerText(),/202611/);assert.equal((await download(incomplete)).evidence.length,12);await incomplete.close();
    const live=await browser.newPage();await live.goto(url);await live.locator('#rankBody tr').first().waitFor();
    await live.locator('#studyDay option[value="20261208"]').waitFor({state:'attached'});
    await live.locator('#studyDay').selectOption('20261208');
    await live.locator('#studyResult').getByText('招金黄金 000506.SZ').waitFor();
    const comparison=live.locator('#studyResult details').filter({has:live.getByText('排名对照、收益分段与逐股数据',{exact:true})});
    assert.equal(await comparison.evaluate(el=>el.open),true);
    const promotionRow=comparison.getByRole('row').filter({has:live.getByRole('cell',{name:'晋级前十',exact:true})});
    assert.deepEqual(await promotionRow.locator('td').allInnerTexts(),['晋级前十','7 / 10','3','4 / 7','+3.84%','+3.84%']);
    assert.equal(await comparison.getByRole('row').filter({hasText:'基础盈利前十'}).locator('td').last().innerText(),'-1.21%');
    assert.match(await live.locator('#studyResult').innerText(),/\+0\.52%（换入减换出）/);
    await live.locator('#studyResult summary').filter({hasText:'研究补充窗口覆盖'}).click();
    await live.locator('#studyResult').getByText(/20日量比 85\/85/).waitFor();
    await live.locator('#studyDay').selectOption('20261210');
    const swapStock=live.locator('#studyResult td').filter({hasText:'002642.SZ'});
    await swapStock.getByRole('img',{name:'盈利、晋级均为当日前十'}).waitFor();assert.equal(await swapStock.textContent(),'荣联科技 🔥 002642.SZ');
    // This cohort will mature later; a historical as-of index tests pending separately.
    await compact(live);
    const coverage=JSON.parse(fs.readFileSync(path.join(docs,"data/forward-training/index.json")));
    await live.locator("#trainingOverview").filter({hasText:"截至"}).waitFor();
    assert.match(await live.locator("#trainingOverview").innerText(),new RegExp("全池 "+coverage.days.reduce((n,d)=>n+d.n,0)+" 条"));
    await live.locator("#training summary").click();
    assert.equal(await live.locator("#trainingDays tr").count(),coverage.days.length);
    for(const href of await live.locator("#trainingDays a").evaluateAll(xs=>xs.map(a=>a.href))){
      assert.equal((await live.request.get(href)).status(),200);
    }
    const total=(field)=>coverage.days.reduce((n,d)=>n+d[field],0);
    const mature=coverage.days.filter(d=>d.n&&d.feature_rows===d.n&&d.promoted_known===d.n&&d.unknown_profit===0).length;
    assert.deepEqual(await live.locator('#progress strong').allTextContents(),[mature,mature,mature].map(String));
    const d=allDays.filter(d=>d.status==='READY').sort((a,b)=>b.D.localeCompare(a.D))[0];
    if(d?.rows?.length&&coverage.days.some(k=>k.D===d.D&&k.feature_path)){
      await live.locator('#evidenceDay').selectOption(d.D);await live.locator('#evidenceBody .eDetail > summary').first().click();
      await live.locator('#evidenceBody .eDetail').first().getByText('查看逐项输入').waitFor();
      assert.match(await live.locator('#evidenceBody .eDetail').first().innerText(),/T 收盘晋级/);await live.locator('#evidenceDay').selectOption('');
    }
    await live.locator('.study summary').click();
    assert.match(await live.locator('#promotionView').innerText(),/Brier 分数/);
    await live.locator('#features .strip > summary').click();
    const defs=JSON.parse(fs.readFileSync(path.join(docs,'data/forward-training/contract-v1.json')));
    assert.match(await live.locator('#quantFields').innerText(),new RegExp(Object.keys(defs.fields).length+" 个 D 日"));
    assert.equal((await live.request.get(new URL('framework.html',url).href)).status(),200);
    await live.locator('#resetFilters').click();
    if(coverage.as_of===base.as_of && allDays.filter(d=>d.status==='READY').length===coverage.days.length){
      assert.equal(await live.locator('#metrics b').nth(3).innerText(),String(total('feature_rows')));
    }
    if(process.env.LAB_SCREENSHOT_DIR){
      for(const width of [1580,390]){await live.setViewportSize({width,height:880});await live.evaluate(()=>window.scrollTo(0,0));await compact(live);await live.screenshot({path:path.join(process.env.LAB_SCREENSHOT_DIR,'dc30-'+width+'.png')});}
    }
    const receipt=await download(live);
    assert.equal(receipt.evidence.length,allDays.filter(d=>d.status==='READY').reduce((n,d)=>n+d.rows.length,0));
    assert.equal(receipt.ranks.length,10);
    if(allDays.some(d=>d.status==='BACKTEST')){await live.locator('#replay').click();assert.equal((await download(live)).evidence.length,allDays.filter(d=>d.status==='BACKTEST').reduce((n,d)=>n+d.rows.length,0));
      if(await live.locator('#next').isEnabled()){const top=await live.locator('#evidenceBody tr').first().innerText();await live.locator('#next').click();assert.notEqual(await live.locator('#evidenceBody tr').first().innerText(),top);await live.locator('#previous').click();assert.equal(await live.locator('#evidenceBody tr').first().innerText(),top);}}
    await live.close();console.log('PASS locally published data, forward and replay view');
  } finally {if(browser)await browser.close();await new Promise(r=>server.close(r))}
}
launch().catch(e=>{console.error(e);process.exitCode=1});
