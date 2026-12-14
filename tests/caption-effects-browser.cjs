// Run against the disposable editor_fixture_server.py.
const {chromium}=require(process.env.OPENMAGIA_PLAYWRIGHT||'playwright');const assert=require('node:assert/strict');
(async()=>{const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true});try{
 const page=await browser.newPage({viewport:{width:1500,height:1000}}),errors=[];page.on('pageerror',e=>errors.push(e.message));page.setDefaultTimeout(5000);
 await page.goto(process.env.OPENMAGIA_TEST_URL||'http://127.0.0.1:18730');await page.waitForFunction(()=>typeof state!=='undefined'&&state?.media?.length);
 await page.evaluate(async()=>{setHubView('editor');const track=state.tracks.find(t=>t.kind==='video'),second=await api('/api/clips',{method:'POST',body:{trackId:track.id,mediaId:'m',start:5,in:0,out:2}});await captionEdit({action:'create',clip_ids:['c',second.id],mode:'editorial',text:{c:'Explore Toronto',[second.id]:'The next stop'}});});
 await page.waitForSelector('.captionCue');await page.locator('.captionCue').filter({hasText:'Explore Toronto'}).first().click();
 await page.waitForSelector('.captionFont');assert.equal(await page.getByLabel('Apply caption style to',{exact:true}).count(),0);
 const secondBefore=await page.evaluate(()=>JSON.stringify(state.captionTracks.flatMap(t=>t.cues).find(c=>c.text==='The next stop').style));
 const preset=name=>page.locator('.captionPresets').getByRole('button',{name,exact:true});
 await preset('Glow').click();await page.waitForFunction(()=>document.querySelector('.captionPresets button:last-child')?.getAttribute('aria-pressed')==='true');
 await preset('Boxed').click();await page.waitForFunction(()=>[...document.querySelectorAll('.captionPresets button')].filter(b=>b.getAttribute('aria-pressed')==='true').length===2);
 assert.equal(await preset('Glow').getAttribute('aria-pressed'),'true');assert.equal(await preset('Boxed').getAttribute('aria-pressed'),'true');
 assert.equal(await page.evaluate(()=>JSON.stringify(state.captionTracks.flatMap(t=>t.cues).find(c=>c.text==='The next stop').style)),secondBefore);
 assert.equal(await page.locator('.captionFont').evaluate(node=>node.getBoundingClientRect().height),36);
 await preset('Glow').click();await page.waitForFunction(()=>document.querySelector('.captionPresets button:last-child')?.getAttribute('aria-pressed')==='false');assert.equal(await preset('Boxed').getAttribute('aria-pressed'),'true');
 await page.evaluate(()=>{openTimelineMagia('timeline');const session=magiaChatSession(),proposal={id:'caption-proposal',label:'Add on-screen text',target:'Whole edit',summary:[{clip:'Scene 1',changes:['On-screen text: “Explore Toronto”']}],tasks:[]};session.pending=proposal;session.messages=[{role:'assistant',content:'Review the on-screen text.',proposal}];renderMagiaChat();});
 assert(await page.locator('#magiaChatBody').getByRole('button',{name:'Add on-screen text',exact:true}).isVisible());assert(await page.getByText('On-screen text: “Explore Toronto”',{exact:true}).isVisible());
 assert.deepEqual(errors,[]);console.log('Combined effects with checked state, selected-caption scope, consistent dropdown height and explicit text proposal passed.');
}finally{await browser.close();}})().catch(e=>{console.error(e);process.exitCode=1});
