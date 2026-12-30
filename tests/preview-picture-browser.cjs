// Run against tests/editor_fixture_server.py; edits only its disposable project.
const pw=require(process.env.OPENMAGIA_PLAYWRIGHT || 'playwright');
const assert=require('node:assert/strict');
(async()=>{
 const webkit=process.env.OPENMAGIA_BROWSER==='webkit';
 const browser=webkit?await pw.webkit.launch({headless:process.env.OPENMAGIA_HEADED!=='1'}):await pw.chromium.launch({executablePath:process.env.OPENMAGIA_CHROME||'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--autoplay-policy=no-user-gesture-required']});
 const page=await browser.newPage({viewport:{width:1500,height:1000}});const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.goto(process.env.OPENMAGIA_TEST_URL || 'http://127.0.0.1:18730');await page.waitForFunction(()=>typeof state!=='undefined'&&state?.media?.length);await page.evaluate(()=>setHubView('editor'));
 await page.waitForTimeout(800);
 await page.evaluate(()=>{ // The same place and moment a person presses Play.
  window.measured={frames:0,off:[],seeks:0};const clip=findClip('c'),video=getVideoEl(mediaById(clip.mediaId),clip.id);
  const native=Object.getOwnPropertyDescriptor(HTMLMediaElement.prototype,'currentTime');
  Object.defineProperty(video,'currentTime',{configurable:true,get(){return native.get.call(video)},set(v){measured.seeks++;native.set.call(video,v)}});
  const note=(now,data)=>{const audio=Object.values(audioEls).find(a=>a.dataset.mediaId===clip.mediaId);if(playing&&audio&&audio.currentTime>.6){measured.frames++;measured.off.push(audio.currentTime-soundDelay()-data.mediaTime);}video.requestVideoFrameCallback(note);};
  video.requestVideoFrameCallback(note);
 });
 await page.locator('#playBtn').click();await page.waitForTimeout(3000);
 const result=await page.evaluate(()=>{const o=measured.off.slice().sort((a,b)=>a-b),r={fps:measured.frames/2.4,median:o[o.length>>1],low:o[Math.floor(o.length*.05)],high:o[Math.floor(o.length*.95)],seeks:measured.seeks,delay:soundDelay()};pause();return r;});
 console.log(JSON.stringify(result));
 assert(result.fps>15,'too few pictures');assert(Math.abs(result.median)<.05);assert(result.high<.1&&result.low>-.1);assert(result.seeks<=4);
 // A picture that fell behind catches up with few changes of speed.
 const caught=await page.evaluate(async()=>{const c=findClip('c'),v=getVideoEl(mediaById(c.mediaId),c.id);seekTo(0);play();await new Promise(r=>setTimeout(r,600));let changes=0;v.addEventListener('ratechange',()=>changes++);
  const off=()=>Object.values(audioEls).find(a=>a.dataset.mediaId===c.mediaId).currentTime-soundDelay()-v.currentTime;v.currentTime-=.15;await new Promise(r=>setTimeout(r,100));const before=off();await new Promise(r=>setTimeout(r,1900));const after=off();pause();return {before,after,changes};});
 console.log(JSON.stringify(caught));assert(caught.before>.08);assert(Math.abs(caught.after)<.045);assert(caught.changes<=8);
 // Paused, the exact frame under the playhead is shown and nothing keeps running.
 const still=await page.evaluate(async()=>{seekTo(1.5);drawNow();await new Promise(r=>setTimeout(r,500));const c=findClip('c'),v=getVideoEl(mediaById(c.mediaId),c.id);return {paused:v.paused,off:Math.abs(v.currentTime-clipSourceTime(c,1.5-c.start))};});
 assert(still.paused);assert(still.off<.012);assert.deepEqual(errors,[]);await browser.close();
})().catch(e=>{console.error(e);process.exit(1);});
