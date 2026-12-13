// Start tests/editor_fixture_server.py with OPENMAGIA_TEST_GUIDED=1 first.
const {chromium}=require(process.env.OPENMAGIA_PLAYWRIGHT||'playwright');
const assert=require('node:assert/strict');
(async()=>{
 const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true});
 try{
  const page=await browser.newPage({viewport:{width:1500,height:1000}}),errors=[];
  page.on('pageerror',error=>errors.push(error.message));
  await page.goto('http://127.0.0.1:18730');await page.waitForFunction(()=>typeof state!=='undefined'&&state?.media?.length);
  await page.evaluate(()=>setHubView('editor'));await page.locator('.clip[data-clip="c"]').click({position:{x:40,y:20}});
  await page.locator('#timelineMagiaBtn').click();
  await page.waitForSelector('.magiaChatWelcome');assert.equal(await page.locator('.magiaChatIdea').count(),4);assert.equal(await page.locator('#timelineMagiaSheet input[type=checkbox]').count(),0);
  await page.waitForFunction(()=>document.querySelector('.magiaChatPanel').getBoundingClientRect().right<=innerWidth+.5);
  await page.screenshot({path:'/tmp/openmagia-magia-welcome.png'});
  const tracks=await page.evaluate(()=>JSON.stringify(state.tracks));
  await page.getByRole('button',{name:'What can you do?',exact:false}).click();
  await page.waitForSelector('.magiaChatMessage.assistant');await page.waitForFunction(()=>!magiaChatSession().busy);
  assert.equal(await page.evaluate(()=>JSON.stringify(state.tracks)),tracks);assert.equal(await page.locator('.magiaChatProposal').count(),0);
  await page.getByRole('button',{name:'Warmer picture',exact:true}).click();
  await page.waitForSelector('.magiaChatProposal');await page.waitForFunction(()=>!magiaChatSession().busy);
  assert.equal(await page.evaluate(()=>JSON.stringify(state.tracks)),tracks);
  assert.equal(await page.locator('.magiaChatProposal').last().getByText('Beach',{exact:true}).count(),2); // Target and changed clip.
  await page.screenshot({path:'/tmp/openmagia-magia-proposal.png'});
  await page.getByRole('button',{name:'Apply changes',exact:true}).click();await page.waitForSelector('.magiaChatEdit');await page.waitForFunction(()=>!magiaChatSession().busy);
  assert(await page.evaluate(()=>findClip('c').color.temperature>0));
  await page.screenshot({path:'/tmp/openmagia-magia-applied.png'});
  await page.locator('#timelineMagiaClose').click();await page.locator('#timelineMagiaBtn').click();await page.waitForSelector('.magiaChatEdit');
  await page.locator('.magiaChatEdit button').first().click();await page.waitForFunction(()=>!magiaChatSession().busy&&!magiaChatSession().edits.length);
  assert.equal(await page.evaluate(()=>JSON.stringify(state.tracks)),tracks);
  console.log('Welcome, real clip selection, capability chat, clickable replies, read-only proposal, confirmed apply, reopen and reset passed');
  // Enter sends a message; Shift+Enter is reserved for a newline.
  await page.locator('#magiaChatInput').fill('Make the cuts smoother, without changing the color or pacing.');await page.locator('#magiaChatInput').press('Enter');await page.waitForFunction(()=>!magiaChatSession().busy&&!!magiaChatSession().pending);
  assert.equal(await page.evaluate(()=>magiaChatSession().pending.options.color),false);
  assert.equal(await page.evaluate(()=>magiaChatSession().pending.options.pacing),false);
  await page.getByRole('button',{name:'Not now',exact:true}).click();assert.equal(await page.evaluate(()=>JSON.stringify(state.tracks)),tracks);
  await page.setViewportSize({width:900,height:650});await page.screenshot({path:'/tmp/openmagia-magia-compact.png'});
  const overflow=await page.locator('.magiaChatPanel').evaluate(el=>el.scrollWidth>el.clientWidth);assert.equal(overflow,false);
  assert.deepEqual(errors,[]);console.log('Exclusions, cancellation, keyboard send and compact layout passed; no browser errors');
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
