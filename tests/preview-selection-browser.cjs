// Run against the disposable editor_fixture_server.py.
const {chromium}=require(process.env.OPENMAGIA_PLAYWRIGHT||'playwright');const assert=require('node:assert/strict');
(async()=>{const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true});try{
 const page=await browser.newPage({viewport:{width:1500,height:1000}}),errors=[];page.on('pageerror',e=>errors.push(e.message));page.setDefaultTimeout(5000);
 await page.goto(process.env.OPENMAGIA_TEST_URL||'http://127.0.0.1:18730');await page.waitForFunction(()=>typeof state!=='undefined'&&state?.media?.length);
 await page.evaluate(async()=>{setHubView('editor');await captionEdit({action:'create',clip_ids:['c'],mode:'editorial',text:{c:'Toronto awaits'}});seekTo(1);select({type:'clip',id:'c'});drawNow();});
 await page.waitForFunction(()=>captionView.cues[0]?.renderedImage?.captionBounds);
 const time=await page.evaluate(()=>playTime);
 const video=await page.locator('#preview').boundingBox(),stage=await page.locator('#previewStage').boundingBox();
 await page.mouse.click(stage.x+8,stage.y+8);assert.equal(await page.evaluate(()=>sel),null);assert.equal(await page.locator('#previewTransform').getAttribute('aria-hidden'),'true');
 await page.mouse.click(video.x+video.width*.4,video.y+video.height*.3);assert.equal(await page.evaluate(()=>sel?.id),'c');assert(await page.locator('.clip[data-clip="c"]').evaluate(el=>el.classList.contains('sel')));
 const text=await page.evaluate(()=>previewCaptionRect(captionView.cues[0]));
 // Caption wins over the already selected video bounding box.
 await page.mouse.click(text.left+text.width/2,text.top+text.height/2);
 const id=await page.evaluate(()=>captionView.cues[0].id);assert.equal(await page.evaluate(()=>sel?.type),'caption');assert.equal(await page.evaluate(()=>sel?.id),id);
 assert(await page.locator('.captionCue.sel').count());assert(await page.locator('#captionDragHandle').isVisible());assert.equal(await page.locator('#previewTransform').getAttribute('aria-hidden'),'true');
 await page.mouse.click(stage.x+8,stage.y+8);assert.equal(await page.evaluate(()=>sel),null);assert(await page.locator('#captionDragHandle').isHidden());assert.equal(await page.locator('.captionCue.sel').count(),0);
 await page.locator('.captionCue').first().click();assert.equal(await page.evaluate(()=>sel?.id),id);assert(await page.locator('#captionDragHandle').isVisible());
 await page.mouse.click(video.x+video.width*.4,video.y+video.height*.3);assert.equal(await page.evaluate(()=>sel?.type),'clip');assert(await page.locator('#captionDragHandle').isHidden());
 assert.equal(await page.evaluate(()=>playTime),time);assert.deepEqual(errors,[]);
 console.log('Viewer video/text selection, timeline parity, bounding boxes, empty-space deselection and fixed playhead passed.');
}finally{await browser.close();}})().catch(e=>{console.error(e);process.exitCode=1});
