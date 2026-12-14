const {chromium}=require(process.env.OPENMAGIA_PLAYWRIGHT||'playwright');
const assert=require('node:assert/strict');
(async()=>{const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true});try{
 const page=await browser.newPage({viewport:{width:1500,height:1000}});
 await page.goto(process.env.OPENMAGIA_TEST_URL||'http://127.0.0.1:18730');
 await page.waitForFunction(()=>typeof state!=='undefined'&&state?.media?.length);
 await page.evaluate(()=>{setHubView('editor');const board={id:'summary-review',cast:[],scenes:[{id:'shot-1',name:'Scene 1',prompt:'A city adventure',seconds:5,approved:true}]};productionView.data={board,requests:[]};reviewApprovedSelection(board,board.scenes,false);});
 const sheet=page.locator('#timelineMagiaSheet');
  await page.evaluate(()=>{productionView.data.board.cast=[{id:'missing',name:'Manni',description:'A girl from Rockstar',shot_ids:['shot-1'],preview_status:'not generated'}];renderMagiaChat();});
  const summary=sheet.locator('.castReviewSummary');
  assert(await summary.getByRole('heading',{name:'Prepare scenes for production'}).isVisible());
  assert((await summary.locator('.castReviewReadiness').textContent()).includes('Manni'));
  const confirm=summary.getByRole('button',{name:'Confirm selected scenes and continue',exact:true});assert(await confirm.isDisabled());
  assert.equal(await confirm.evaluate(el=>getComputedStyle(el).backgroundColor),'rgb(48, 39, 68)');
  const generate=summary.getByRole('button',{name:'Generate Manni reference',exact:true});assert(await generate.isEnabled());
  assert(await generate.evaluate(el=>el.classList.contains('ghost')));
  await page.evaluate(()=>{productionView.data.board.cast[0].character_id='approved-manni';renderMagiaChat();});
  assert(await confirm.isEnabled());assert.equal(await confirm.evaluate(el=>getComputedStyle(el).backgroundColor),'rgb(121, 80, 235)');
  assert((await summary.locator('.castReviewFooter').textContent()).includes('Nothing is generated'));

 await page.waitForTimeout(300);
 await page.screenshot({path:'/tmp/openmagia-production-summary.png'});
 console.log('Summary hierarchy, missing references, secondary generation, purple confirmation and readiness gate passed.');
 }finally{await browser.close();}})().catch(e=>{console.error(e);process.exit(1)});
