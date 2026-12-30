// Run against tests/editor_fixture_server.py; edits only its disposable project.
const {chromium}=require(process.env.OPENMAGIA_PLAYWRIGHT || 'playwright');
const assert=require('node:assert/strict');
(async()=>{
 const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true});
 const page=await browser.newPage({viewport:{width:1500,height:1000}});const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.goto(process.env.OPENMAGIA_TEST_URL || 'http://127.0.0.1:18730');await page.waitForFunction(()=>typeof state!=='undefined'&&state?.media?.length);await page.evaluate(()=>setHubView('editor'));
 // Only real clips belong on the timeline: a song that went to Media once stayed here as "awaiting review".
 assert.deepEqual(await page.evaluate(()=>{
  const saved=productionView.data;productionView.data={...(saved||{}),requests:[{id:'r',action:'media',kind:'music',status:'awaiting review',jobs:[],shots:[{id:'s',name:'Finished song',seconds:30}]}]};
  renderTimeline();const text=document.querySelector('#timelineMagiaSheet')&&[...document.querySelectorAll('.tlrow')].map(r=>r.textContent).join(' ');productionView.data=saved;renderTimeline();
  return [/Finished song|awaiting review/.test(text),text.length>0];
 }),[false,true]);
 const drag=await page.evaluate(async()=>{
  const c=findClip('c'),tr=state.tracks.find(t=>t.clips.includes(c)),el=clipElById(c.id),r=el.getBoundingClientRect();
  let paints=0;const original=positionClip;positionClip=(...args)=>{paints++;original(...args)};
  el.dispatchEvent(new PointerEvent('pointerdown',{button:0,clientX:r.left+30,clientY:r.top+15,bubbles:true}));
  for(let i=1;i<=100;i++)window.dispatchEvent(new PointerEvent('pointermove',{clientX:r.left+30+i,clientY:r.top+15}));
  const before=paints;await new Promise(requestAnimationFrame);const after=paints;
  const stillConnected=el.isConnected;await refresh(true);const sameObject=findClip('c')===c;
  window.dispatchEvent(new PointerEvent('pointerup',{clientX:r.left+130,clientY:r.top+15}));
  positionClip=original;
  return {before,after,stillConnected,sameObject};
 });
 assert.equal(drag.before,0);assert.equal(drag.after,1);assert(drag.sameObject&&drag.stillConnected);
 await page.waitForFunction(()=>timelineEditPending===0);await page.waitForTimeout(200);
 const saved=await page.evaluate(()=>findClip('c').start);assert(saved>0);
 await page.route('**/api/clips',async route=>{if(route.request().method()==='POST')await new Promise(r=>setTimeout(r,400));await route.continue();});
 const drop=await page.evaluate(()=>{
  const tr=state.tracks.find(t=>t.kind==='video'),lane=document.querySelector('.tlane[data-track="'+tr.id+'"]'),r=lane.getBoundingClientRect();dragMedia=state.media[0];
  onLaneDrop({preventDefault(){},clientX:r.left+650,dataTransfer:{getData(){return ''}}},tr,lane);dragMedia=null;
  return {visible:!!lane.querySelector('[data-clip^="pending-"]'),count:tr.clips.length};
 });assert(drop.visible);await page.waitForFunction(()=>timelineEditPending===0);await page.waitForTimeout(200);
 assert.equal(await page.locator('[data-clip^="pending-"]').count(),0);
 const image=await page.evaluate(async()=>{const m=await api('/api/frame',{method:'POST',body:{mediaId:'m',at:'first'}});await refresh(true);return m.id;});
 const imageDrop=await page.evaluate(id=>{
  const tr=state.tracks.find(t=>t.kind==='video'),lane=document.querySelector('.tlane[data-track="'+tr.id+'"]'),r=lane.getBoundingClientRect();dragMedia=mediaById(id);
  onLaneDrop({preventDefault(){},clientX:r.left+900,dataTransfer:{getData(){return ''}}},tr,lane);dragMedia=null;
  return !!lane.querySelector('[data-clip^="pending-"]');
 },image);assert(imageDrop);await page.waitForFunction(()=>timelineEditPending===0);await page.waitForTimeout(200);
 const trim=await page.evaluate(async()=>{
  const c=findClip('c'),handle=clipElById('c').querySelector('.trim.r'),r=handle.getBoundingClientRect(),before=c.out;
  handle.dispatchEvent(new PointerEvent('pointerdown',{button:0,clientX:r.left,clientY:r.top+10,bubbles:true}));
  window.dispatchEvent(new PointerEvent('pointermove',{clientX:r.left-20,clientY:r.top+10}));
  window.dispatchEvent(new PointerEvent('pointerup',{clientX:r.left-20,clientY:r.top+10}));return {before,after:c.out};
 });assert(trim.after<trim.before);await page.waitForFunction(()=>timelineEditPending===0);
 const cursor=await page.evaluate(()=>({bar:getComputedStyle(document.querySelector('#playhead')).cursor,hit:getComputedStyle(document.querySelector('#playhead')).pointerEvents}));assert.equal(cursor.bar,'ew-resize');assert.equal(cursor.hit,'auto');
 assert.deepEqual(errors,[]);console.log(JSON.stringify({drag,saved,drop,cursor:'ew-resize',errors}));await page.screenshot({path:'/tmp/openmagia-timeline-fluidity.png'});await browser.close();
})().catch(e=>{console.error(e);process.exit(1)});
