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
  return {...base,mx04s_replay:undefined,as_of:'20261222',days:[day('20261130','20261201','20261202','READY',[candidate('600101.SH',1,'SETTLED',-.01,sample)]),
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
      const report=structuredClone(sample);
      await page.route('**/'+rootData+'*',r=>r.fulfill({json:report}));await page.route('**/'+archivePath,r=>r.fulfill({body:archiveText,contentType:'application/json'}));await page.goto(url);
      const ranks=page.locator('#rankBody tr'), ev=page.locator('#evidenceBody tr');
      const sync=async ()=>page.waitForFunction(()=>document.querySelectorAll('#rankBody tr').length===10);
      await sync();await compact(page);
      assert.equal(await ranks.count(),10);
      const total=page.locator('#rankTotal'),cells=i=>ranks.nth(i-1).locator('th,td').allTextContents();
      assert.ok(await page.evaluate(()=>document.querySelector('#performance').getBoundingClientRect().top<document.querySelector('#exitStudy').getBoundingClientRect().top));
      assert.equal(await total.innerText(),'+1,340.00');
      const firstCells=await cells(1);
      assert.deepEqual(firstCells.slice(1,4).map(v=>v.trim()),['+1,340.00','2','2']);
      assert.match(firstCells[4],/50(?:\.00)?%/);assert.match(firstCells[5],/0\.67%/);assert.match(firstCells[6],/0\.67%/);assert.match(firstCells[7],/-1\.00%/);
      for(const rank of [2,4])assert.equal((await cells(rank))[1].trim(),'—'); // no fill / pending
      const zero=await cells(3);assert.equal(zero[1].trim(),'0.00');assert.equal(zero[3].trim(),'1');assert.match(zero[4],/^0(?:\.00)?%$/);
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
      const counts=s=>[s.candidates,s.settled,s.no_fill,s.pending,s.realized_equal_budget_cny];
      assert.equal(all.rank_summary.stake_cny,100000);
      assert.deepEqual(counts(all.rank_summary),[11,3,1,7,1340]);
      assert.deepEqual(all.ranks.slice(0,4).map(counts),[[2,2,0,0,1340],[1,0,1,0,null],[1,1,0,0,0],[1,0,0,1,null]]);
      for(let i=0;i<12;i++){assert.equal(all.evidence[i].code,sample.days.find(d=>d.D==='20261204').rows.find(r=>r.profit_rank===i+1).code)}
      await page.evaluate(()=>location.hash='performance');
      await ranks.first().locator('th,td').first().getByRole('button').click();
      assert.equal(new URL(page.url()).hash,'#evidence');
      assert.equal(await page.locator('#rankFilter').inputValue(),'1');assert.equal(await ev.count(),2);
      await page.locator('#rankFilter').selectOption('12');assert.equal(await ev.count(),1);assert.match(await ev.first().innerText(),/600012\.SH/);
      const detail=await download(page);assert.equal(detail.evidence.length,1);
      assert.deepEqual(detail.rank_summary,all.rank_summary); // evidence-only filters leave the top ten unchanged
      await page.locator('#resetFilters').click();
      await page.locator('#rowStatus').selectOption('NO_FILL');assert.equal(await ev.count(),1);assert.match(await ev.first().innerText(),/600002\.SH/);
      await page.locator('#resetFilters').click();
      await page.locator('#query').fill('600001');assert.equal(await ev.count(),1);assert.match(await ev.first().innerText(),/验证样本1/);
      await page.locator('#resetFilters').click();
      await page.locator('#replay').click();await sync();
      assert.equal(await ev.count(),1);assert.match(await ev.first().innerText(),/600999\.SH/);assert.match(await ev.first().innerText(),/-18\.00%/);
      assert.equal(await total.innerText(),'-18,000.00');
      assert.equal((await download(page)).evidence.length,1);
      await page.locator('#forward').click();await page.locator('#latestMonth').click();
      const month=await download(page);assert.equal(month.evidence.length,12);
      assert.deepEqual(counts(month.rank_summary),[10,2,1,7,2340]);
      // Late settlements update the selected month. Exclude rank 11 and round only after summing.
      const updated=report.days.find(d=>d.D==='20261204').rows;
      for(const [rank,net_return] of [[4,-.004321244],[5,.001230056],[11,.09]]){
        Object.assign(updated.find(r=>r.profit_rank===rank),{status:'SETTLED',net_return,reason:'VERIFIED_MINUTE_PROXY'});
      }
      await page.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));
      await total.filter({hasText:'+2,030.88'}).waitFor();
      assert.deepEqual(counts((await download(page)).rank_summary),[10,4,1,5,2030.88]);
      await page.locator('#resetFilters').click();await page.locator('details.precise summary').click();await page.locator('#from').fill('2026-11-30');await page.locator('#to').fill('2026-11-30');
      const solo=await download(page);assert.equal(solo.evidence.length,1);assert.equal(solo.evidence[0].code,'600101.SH');
      assert.deepEqual(counts(solo.rank_summary),[1,1,0,0,-1000]);
      await page.locator('#resetFilters').click();assert.equal((await download(page)).evidence.length,13);
      await compact(page);assert.deepEqual(errors,[]);await page.close();console.log('PASS evidence scope, ranking order, per-stock/status/rank/month/date filters, JSON download at '+width+'px');
    }
    // An MX04-S list carries role assignments and the independent SD01 comparison.
    const mx=await browser.newPage({viewport:{width:375,height:820}});mx.setDefaultTimeout(6000);
    const report=structuredClone(sample), release=report.model.mx04s_release;
    const sourceDay=report.days.find(d=>d.status==='READY');
    report.as_of='20261230';
    report.days=[{...sourceDay,D:'20261230',model_version:release.id,T:'20261231',U:'20270104',
      rows:sourceDay.rows.map(r=>({...r,mx04s_role:release.roles[r.profit_rank-1]||null,
        mx04s_score_source:'MX02-C',mx04s_c_rank:r.profit_rank,sd01_profit_rank:r.promotion_rank,sd01_profit_score:r.profit_score}))},
      {...sourceDay,model_version:'SD01'}];
    report.archives=[];report.model.id=release.id;report.model.official_profit_release=release;
    await mx.route('**/'+rootData+'*',r=>r.fulfill({json:report}));await mx.goto(url);
    const mxFirst=mx.locator('#evidenceBody tr').first();await mxFirst.waitFor();
    assert.equal(await mx.locator('#version').inputValue(),'MX04-S');
    assert.equal(await mx.locator('#evidenceScore').innerText(),'参考分');
    assert.match(await mxFirst.innerText(),/盈1 · 稳健席/);
    await mxFirst.locator('.eDetail > summary').click();
    assert.match(await mxFirst.innerText(),/MX02-C.*SD01 对照/);
    assert.doesNotMatch(await mx.locator('#featureList').innerText(),/MX04-S.*岭回归/);
    assert.equal((await download(mx)).evidence[0].mx04s_role,'稳健席');
    await mx.locator('#version').selectOption('SD01');
    assert.equal(await mx.locator('#evidenceScore').innerText(),'盈利分');
    assert.doesNotMatch(await mxFirst.innerText(),/稳健席/);
    await mx.locator('#version').selectOption('SD01@MX04-S');
    assert.equal((await download(mx)).evidence[0].code,sourceDay.rows.find(r=>r.promotion_rank===1).code);
    assert.equal(await mx.locator('#dualCount').innerText(),'0 / 1 期');
    assert.equal(await mx.locator('#dualMx').innerText(),'—');
    await mx.locator('#dualSizes [data-size="1"]').click();
    assert.equal((await download(mx)).dual_comparison.mx04s_origin,'official');
    await compact(mx);await mx.close();
    console.log('PASS MX04-S model default, seat details, export and historical SD01 selection');
    // A refresh may add a new frozen date while a historical D and top-three slice are open.
    const comp=await browser.newPage();
    const compData=JSON.parse(fs.readFileSync(path.join(docs,'data/exit-study/shadow-comparison.json')));
    const originalDay=compData.days.find(d=>d.D==='20261211');
    assert.equal(originalDay.origins.original057,'replay');
    compData.days=[...compData.days.filter(d=>d.D<='20261211')];
    compData.as_of=originalDay.D; // Simulate the snapshot before 12/14, even as the live archive grows.
    const dates=comp.locator('#shadow-date'), size=comp.locator('#shadow-size'), panel=comp.locator('#shadow-results');
    await comp.route('**/exit-study/shadow-comparison.json*',r=>r.fulfill({json:compData}));
    await comp.goto(url);
    await panel.getByRole('cell',{name:/原版 057.*历史回放/}).waitFor();
    assert.equal(await dates.inputValue(),originalDay.D);
    const totalRow=comp.locator('#shadow-totals table').first().getByRole('row').filter({has:comp.getByRole('cell',{name:/原版 057/})});
    const historyMode=comp.locator('#shadow').getByRole('button',{name:'历史累计',exact:true});
    assert.equal(await comp.locator('#shadow-history-panel').isVisible(),false);
    await historyMode.click();
    assert.equal(await historyMode.getAttribute('aria-pressed'),'true');
    assert.equal(await panel.isVisible(),false);
    assert.equal(await dates.isVisible(),false);
    const toolbar=comp.locator('#shadow .shadow-controls');
    const currentLabel=comp.locator('#shadow-release');
    assert.match(await currentLabel.innerText(),/当前出榜模型.*MX04-S/);
    assert.equal(await comp.locator('#version .current-version').getAttribute('value'),'MX04-S');
    assert.match(await comp.locator('#modelInfo').innerText(),/SD01[\s\S]+413 项[\s\S]+10:19/);
    assert.match(await currentLabel.innerText(),/2026-12-30/);
    await comp.locator('#shadow-totals tbody tr').filter({hasText:'MX04-S'}).first().locator('.model-current').waitFor();
    assert.equal(await totalRow.locator('.model-current').count(),0);
    for(const width of [1280,375]){
      await comp.setViewportSize({width,height:850});
      await compact(comp);
      const controls=await toolbar.locator('select:visible, button:visible').evaluateAll(nodes=>nodes.map(n=>{
        const r=n.getBoundingClientRect();return {x:r.x,y:r.y,right:r.right,bottom:r.bottom};
      }));
      assert.equal(controls.length,3);
      for(const [i,a] of controls.entries())for(const b of controls.slice(i+1)){
        assert.ok(a.right<=b.x+1||b.right<=a.x+1||a.bottom<=b.y+1||b.bottom<=a.y+1,'overlapping model comparison controls');
        if(width>=1024)assert.ok(Math.abs(a.bottom-b.bottom)<=2,'misaligned model comparison controls');
      }
    }
    await comp.setViewportSize({width:1280,height:850});
    await comp.locator('#shadow-scope').selectOption('replay');
    const archived057=compData.cumulative.replay['10'].original057;
    assert.ok(archived057.closed>0);
    assert.match(await totalRow.innerText(),new RegExp(archived057.closed+" / "+archived057.n));
    assert.ok((await totalRow.innerText()).includes((archived057.win_rate*100).toFixed(2)+'%'));
    await comp.locator('#shadow-scope').selectOption('forward');
    assert.ok((await totalRow.innerText()).includes(compData.cumulative.forward['10'].original057.days?'席':'暂无记录'));

    await historyMode.click();
    assert.equal(await panel.isVisible(),true);
    assert.equal(await panel.locator('table').first().locator('tbody tr').count(),6);
    await panel.getByRole('cell',{name:/MX04-S.*暂无排名/}).waitFor();
    assert.match(await panel.innerText(),/MX04-S 与 SD01 竞价前冻结对照/);
    await panel.getByRole('cell',{name:/SD01.*暂无排名/}).waitFor();
    await dates.selectOption('20261208');await size.selectOption('3');
    await historyMode.click();
    await comp.locator('#shadow-scope').selectOption('replay');
    const nextD='20261214';
    compData.days.push({...originalDay,D:nextD,comparison_path:'exit-study/comparisons/'+nextD+'.json',
      official_version:'SD01',groups:{...originalDay.groups,sd01:originalDay.groups.official},
      origins:{...originalDay.origins,rank4:'prospective',original057:'prospective',sd01:'official'}});
    compData.as_of=nextD;
    await comp.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));
    await dates.locator('option[value="'+nextD+'"]').waitFor({state:'attached'});
    assert.equal(await dates.inputValue(),'20261208');assert.equal(await size.inputValue(),'3');
    assert.equal(await historyMode.getAttribute('aria-pressed'),'true');
    assert.equal(await comp.locator('#shadow-scope').inputValue(),'replay');
    await historyMode.click();
    assert.equal(await dates.inputValue(),'20261208');

    await dates.selectOption(nextD);await size.selectOption('10');
    await panel.getByRole('cell',{name:/SD01.*正式榜/}).waitFor();
    await panel.getByRole('cell',{name:/原版 057.*前瞻对照/}).waitFor();
    assert.match(await comp.locator('#shadow-comparison-file').getAttribute('href'),/20261214\.json$/);
    await comp.close();
    const incomplete=await browser.newPage();await incomplete.route('**/'+rootData,r=>r.fulfill({json:sample}));await incomplete.route('**/'+archivePath,r=>r.fulfill({json:{...archive,days:[]}}));await incomplete.goto(url);await incomplete.locator('#rankBody tr').first().waitFor();assert.match(await incomplete.locator('#loadState').innerText(),/202611/);assert.equal((await download(incomplete)).evidence.length,12);await incomplete.close();
    if(base.as_of==='20261211'){
      const revisions=JSON.parse(fs.readFileSync(path.join(docs,'data/exit-study/index.json')));
      const initial=structuredClone(revisions);
      const late=initial.days.find(d=>d.D==='20261209');
      late.exit_history.snapshots=late.exit_history.snapshots.filter(v=>v.as_of<initial.as_of);
      late.revisions=late.revisions.filter(v=>v.as_of<initial.as_of);
      const previous=late.exit_history.snapshots.at(-1);
      late.exit_history.exit_dates=previous.exit_dates;
      late.exit_history.pool_exit_dates=previous.pool_exit_dates;
      const following=await browser.newPage();
      let published=initial;
      await following.route('**/exit-study/index.json*',r=>r.fulfill({json:published}));
      await following.goto(url);
      await following.locator('#studyDay option[value="20261209"]').waitFor({state:'attached'});
      await following.locator('#studyHistory').click();
      const end=following.locator('#studyEnd option:checked'),tiles=following.locator('#studyResult .exitCards');
      await end.filter({hasText:'2026-12-10'}).waitFor({state:'attached'});
      await tiles.getByText('25.00%',{exact:true}).waitFor();
      published=revisions;
      await following.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));
      await end.filter({hasText:'2026-12-11'}).waitFor({state:'attached'});
      await tiles.getByText('36.67%',{exact:true}).waitFor();
      assert.equal(await following.locator('#studyHistory').getAttribute('aria-pressed'),'true');
      await following.close();
      const refreshing=await browser.newPage(),earlier=structuredClone(base);
      const held=earlier.days.find(d=>d.D==='20261207').rows.find(r=>r.code==='000062.SZ');
      Object.assign(held,{status:'DEFERRED',net_return:null});
      const final=earlier.final_coverage['20261207'];final.settled--;final.unknown_profit++;
      let report=earlier;
      await refreshing.route('**/'+rootData+'*',route=>route.fulfill({json:report}));
      await refreshing.goto(url);
      await refreshing.locator('#progress strong').first().getByText('1',{exact:true}).waitFor();
      const gap=refreshing.locator('#sortingValue'),quality=refreshing.locator('#quality');
      await gap.getByText('1 天',{exact:true}).waitFor();
      await refreshing.locator('#version').selectOption('');
      await refreshing.locator('#evidenceDay').selectOption('20261207');
      await refreshing.locator('#query').fill('深圳华强');
      await refreshing.locator('#studyDay').selectOption('20261208');
      await refreshing.locator('#shadow').getByRole('button',{name:'历史累计',exact:true}).click();
      await refreshing.locator('#shadow-size').selectOption('3');
      await refreshing.locator('#shadow-scope').selectOption('replay');
      report=base;await refreshing.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));
      await gap.getByText('2 天',{exact:true}).waitFor();await refreshing.locator('#progress strong').first().getByText('2',{exact:true}).waitFor();
      assert.match(await gap.innerText(),/2026-12-07、2026-12-08/);
      assert.match(await refreshing.locator('#readyNote').innerText(),/盈利前十已结清 3 期，全池最终席位结果齐全 2 期/);
      assert.match(await gap.innerText(),/盈利前十已结清\s*3 期/);
      assert.match(await gap.innerText(),/博菲电气（盈33，到期受限）/);
      for(const v of ['-2.80%','-0.23%','-2.57%'])assert.ok((await gap.innerText()).includes(v));
      await gap.getByText('逐日纳入与等待原因').click();
      assert.match(await gap.innerText(),/2026-12-09 · 到期受限 1 只/);
      assert.match(await gap.innerText(),/2026-12-10 · 等待退出日 2026-12-14/);
      for(const [lbl,n] of [['等待退出日',81],['到期受限待退出',1],['确认未成交',7]])await quality.getByText(lbl+' '+n,{exact:true}).waitFor();
      assert.match(await quality.innerText(),/扣费成交已结算\s+149/);
      assert.match(await quality.innerText(),/T 竞价有行情\s+200/);
      assert.equal(await refreshing.locator('#version').inputValue(),'');
      assert.equal(await refreshing.locator('#evidenceDay').inputValue(),'20261207');
      assert.equal(await refreshing.locator('#studyDay').inputValue(),'20261208');
      assert.equal(await refreshing.locator('#shadow-history').getAttribute('aria-pressed'),'true');
      assert.equal(await refreshing.locator('#shadow-scope').inputValue(),'replay');assert.equal(await refreshing.locator('#shadow-size').inputValue(),'3');
      const evidence=refreshing.locator('#evidenceBody .eDetail');await evidence.locator('summary').click();
      assert.match(await evidence.innerText(),/实际模拟退出　2026-12-10/);
      assert.equal((await refreshing.request.get(await evidence.getByText('最终退出证据').getAttribute('href'))).status(),200);
      await refreshing.close();console.log('PASS final deferred exit refresh, mature days, daily exclusions, user filters');
    }
    if(base.mx04s_replay){
      const both=await browser.newPage({viewport:{width:1350,height:920}});both.setDefaultTimeout(8000);
      const jsErrors=[];both.on('pageerror',e=>jsErrors.push(String(e)));
      await both.goto(url+'?scope=replay');
      await both.locator('#dualCompare').waitFor();
      assert.equal(await both.locator('#version').inputValue(),'MX04-S');
      const replayJson=await download(both);
      assert.equal(replayJson.scope,'BACKTEST');
      assert.equal(replayJson.evidence.length,413);
      assert.equal(replayJson.signal_dates.length,12);
      assert.equal(replayJson.dual_comparison.sd01_origin,'official');
      assert.equal(replayJson.dual_comparison.mx04s_origin,'replay');
      assert.equal(replayJson.dual_comparison.size,3);
      assert.equal(replayJson.evidence[0].official_version,'SD01');
      assert.match(await both.locator('#scopeNote').innerText(),/事后复算/);
      await both.locator('#evidenceBody .eDetail > summary').first().click();
      await both.locator('#evidenceBody .eDetail').first().getByText('查看逐项输入').waitFor();
      assert.match(await both.locator('#evidenceBody .eDetail').first().innerText(),/正式榜版本.*SD01/);
      for(const w of [1350,375]){
        await both.setViewportSize({width:w,height:940});await both.evaluate(()=>window.scrollTo(0,0));
        await compact(both);
        if(process.env.LAB_SCREENSHOT_DIR)await both.screenshot({path:path.join(process.env.LAB_SCREENSHOT_DIR,'replay-'+w+'.png')});
      }
      await both.locator('#dualDetails summary').click();
      assert.equal(await both.locator('#dualRows tr').count(),12);
      for(const n of [1,10,3]){
        await both.locator('#dualSizes [data-size="'+n+'"]').click();
        const stats=(await download(both)).dual_comparison;
        assert.equal(stats.size,n);
        assert.equal(await both.locator('#dualCount').innerText(),stats.matched+' / 12 期');
        for(const [id,v] of [['dualMx',stats.mx04s.pnl_cny],['dualSd',stats.sd01.pnl_cny],['dualDelta',stats.difference_cny]]){
          assert.equal(Number((await both.locator('#'+id).innerText()).replaceAll(',','')),v);
        }
      }
      await both.locator('#version').selectOption('SD01@MX04-S');
      const control=await download(both);
      assert.equal(control.evidence.length,413);
      assert.equal(control.evidence[0].code,allDays.find(d=>d.D==='20261229').rows.find(r=>r.profit_rank===1).code);
      await both.locator('.precise summary').click();await both.locator('#to').fill('2026-12-14');
      assert.equal((await download(both)).dual_comparison.days,1);
      await both.locator('#forward').click();
      await both.locator('#resetFilters').click();
      const current=await download(both);
      assert.equal(current.scope,'READY');
      assert.equal(current.evidence.length,allDays.filter(d=>d.status==='READY').reduce((n,d)=>n+d.rows.length,0));
      assert.equal(current.evidence.some(r=>r.ranking_origin==='replay'),false);
      await both.locator('#openReplay').click();assert.equal(await both.locator('#version').inputValue(),'MX04-S');
      assert.equal((await download(both)).evidence.length,413);
      await both.locator('#shadow-date').selectOption('20261229');
      assert.match(await both.locator('#shadow-results').innerText(),/MX04-S.*历史回放/);
      assert.equal(await both.locator('#shadow-replay-file').isVisible(),true);
      assert.deepEqual(jsErrors,[]);await both.close();
      console.log('PASS actual dual replay, paired controls, daily details, export, mobile and forward isolation');
    }
    const live=await browser.newPage();await live.goto(url);await live.locator('#rankBody tr').first().waitFor();
    await live.locator('#resetFilters').click();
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
    if(base.as_of==='20261211'){
      const study=live.locator('#exitStudy'),history=study.getByRole('button',{name:'历史累计',exact:true});
      const start=study.locator('#studyStart'),end=study.locator('#studyEnd'),cards=study.locator('.exitCards strong');
      await history.click();
      await cards.getByText('36.67%',{exact:true}).waitFor();
      assert.match(await start.locator('option:checked').innerText(),/2026-12-07/);
      assert.match(await end.locator('option:checked').innerText(),/2026-12-11/);
      assert.deepEqual((await cards.allInnerTexts()).slice(0,3),['-1.27%','36.67%','+0.22%']);
      await end.selectOption('20261209');
      await cards.getByText('11.11%',{exact:true}).waitFor();
      assert.deepEqual((await cards.allInnerTexts()).slice(0,3),['-3.85%','11.11%','-0.24%']);
      await end.selectOption('20261210');
      await start.selectOption('20261208');
      await cards.getByText('40.00%',{exact:true}).waitFor();
      assert.equal(await cards.first().innerText(),'-1.15%');
      await live.setViewportSize({width:375,height:812});
      await compact(live);
      await live.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));
      assert.equal(await history.getAttribute('aria-pressed'),'true');
      assert.equal(await start.inputValue(),'20261208');
      assert.equal(await end.inputValue(),'20261210');
      await history.click();
      assert.equal(await study.locator('#studyDay').inputValue(),'20261210');
      await live.setViewportSize({width:1280,height:900});
      console.log('PASS independent exit history, real close dates and partial seats');
    }
    const coverage=JSON.parse(fs.readFileSync(path.join(docs,"data/forward-training/index.json")));
    await live.locator("#trainingOverview").filter({hasText:"截至"}).waitFor();
    assert.match(await live.locator("#trainingOverview").innerText(),new RegExp("全池 "+coverage.days.reduce((n,d)=>n+d.n,0)+" 条"));
    await live.locator("#training summary").click();
    assert.equal(await live.locator("#trainingDays tr").count(),coverage.days.length);
    for(const href of await live.locator("#trainingDays a").evaluateAll(xs=>xs.map(a=>a.href))){
      assert.equal((await live.request.get(href)).status(),200);
    }
    const total=(field)=>coverage.days.reduce((n,d)=>n+d[field],0);
    const mature=coverage.days.filter(d=>d.n&&d.feature_rows===d.n&&d.promoted_known===d.n&&base.final_coverage[d.D]?.unknown_profit===0).length;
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
    const active=base.model.official_profit_release?.id;
    const closed=allDays.filter(d=>d.status==='READY'&&d.model_version===active).flatMap(d=>d.rows)
      .filter(r=>r.profit_rank<=10&&r.status==='SETTLED'&&Number.isFinite(r.net_return));
    if(active&&closed.length){
      await live.locator('#version').selectOption(active);
      const {rank_summary}=await download(live);
      assert.equal(rank_summary.settled,closed.length);
      assert.equal(rank_summary.realized_equal_budget_cny,Number((closed.reduce((s,r)=>s+r.net_return,0)*100000).toFixed(2)));
    }
    if(allDays.some(d=>d.status==='BACKTEST')){await live.locator('#replay').click();assert.equal((await download(live)).evidence.length,allDays.filter(d=>d.status==='BACKTEST').reduce((n,d)=>n+d.rows.length,0));
      if(await live.locator('#next').isEnabled()){const top=await live.locator('#evidenceBody tr').first().innerText();await live.locator('#next').click();assert.notEqual(await live.locator('#evidenceBody tr').first().innerText(),top);await live.locator('#previous').click();assert.equal(await live.locator('#evidenceBody tr').first().innerText(),top);}}
    await live.close();console.log('PASS locally published data, forward and replay view');
  } finally {if(browser)await browser.close();await new Promise(r=>server.close(r))}
}
launch().catch(e=>{console.error(e);process.exitCode=1});
