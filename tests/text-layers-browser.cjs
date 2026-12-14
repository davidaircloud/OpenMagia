// Run against the disposable editor_fixture_server.py.
const {chromium}=require(process.env.OPENMAGIA_PLAYWRIGHT||'playwright');const assert=require('node:assert/strict');
(async()=>{const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true});try{
 const page=await browser.newPage({viewport:{width:1500,height:1000}}),errors=[];page.on('pageerror',e=>errors.push(e.message));page.setDefaultTimeout(5000);
 await page.goto(process.env.OPENMAGIA_TEST_URL||'http://127.0.0.1:18730');await page.waitForFunction(()=>typeof state!=='undefined'&&state?.media?.length);
 await page.evaluate(async()=>{setHubView('editor');await captionEdit({action:'create',mode:'editorial',clip_ids:['c'],text:'Original title'});select({type:'clip',id:'c'});});
 await page.locator('[data-clip-tab="captions"]').click();
 await page.getByLabel('Text 1 content',{exact:true}).waitFor();assert.equal(await page.getByLabel('Text 1 content',{exact:true}).inputValue(),'Original title');
 await page.getByRole('button',{name:'Add text layer',exact:true}).click();await page.waitForFunction(()=>document.activeElement?.getAttribute('aria-label')==='Text 2 content');await page.getByLabel('Text 2 content',{exact:true}).fill('Second title');
 assert.equal(await page.getByRole('button',{name:'Add text layer',exact:true}).count(),1);
 await page.waitForFunction(()=>state.captionTracks.some(t=>t.cues.some(c=>c.text==='Second title')));
 assert.equal(await page.getByLabel('Text 2 content',{exact:true}).evaluate(node=>document.activeElement===node),true);
 await page.waitForFunction(()=>captionView.cues.length===2);await page.getByLabel('Text 2 content',{exact:true}).waitFor();
 assert.equal(await page.getByLabel('Text 1 content',{exact:true}).inputValue(),'Original title');assert.equal(await page.locator('.captionRow').count(),2);
 await page.waitForFunction(()=>document.querySelectorAll('#timelineConnections path').length===2);
 await page.getByLabel('Text 1 content',{exact:true}).fill('Updated original');await page.getByLabel('Text 1 content',{exact:true}).press('Tab');
 await page.waitForFunction(()=>captionView.cues.some(c=>c.text==='Updated original'));
 assert(await page.evaluate(()=>captionView.cues.some(c=>c.text==='Second title')));
 await page.evaluate(async()=>{await editorTool('detach-audio',{clip_id:'c',detach:true});await refresh(true);});
 await page.waitForFunction(()=>document.querySelectorAll('#timelineConnections path').length===3);
 await page.screenshot({path:'/tmp/openmagia-linked-text-layers.png'});
 await page.evaluate(async()=>{await editorTool('detach-audio',{clip_id:'c',detach:false});await refresh(true);});
 await page.waitForFunction(()=>document.querySelectorAll('#timelineConnections path').length===2);
 await page.evaluate(async()=>{const cue=captionView.cues.find(c=>c.text==='Second title');await captionEdit({action:'detach',scope:{cue_ids:[cue.id]}});});
 await page.waitForFunction(()=>document.querySelectorAll('#timelineConnections path').length===1);
 await page.reload();await page.waitForFunction(()=>captionView.cues.length===2);
 assert(await page.evaluate(()=>captionView.cues.some(c=>c.text==='Updated original')&&captionView.cues.some(c=>c.text==='Second title')));
 assert.deepEqual(errors,[]);console.log('Existing text, independent edits, stacked text tracks, persisted layers and caption/audio connection lifecycle passed.');
}finally{await browser.close();}})().catch(e=>{console.error(e);process.exitCode=1});
