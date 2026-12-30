// Run against tests/editor_fixture_server.py with OPENMAGIA_TEST_SPEECH=1; edits only its disposable project.
// Listens to the signal that leaves the mixer. A player's own clock can look right while the sound is late.
const pw=require(process.env.OPENMAGIA_PLAYWRIGHT || 'playwright');
const assert=require('node:assert/strict');
(async()=>{
 const webkit=process.env.OPENMAGIA_BROWSER==='webkit';
 const browser=webkit?await pw.webkit.launch({headless:process.env.OPENMAGIA_HEADED!=='1'}):await pw.chromium.launch({executablePath:process.env.OPENMAGIA_CHROME||'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--autoplay-policy=no-user-gesture-required']});
 const page=await browser.newPage({viewport:{width:1500,height:1000}});const errors=[];page.on('pageerror',e=>errors.push(e.message));
 let slow=0;await page.route('**/sound/**',async route=>{if(slow)await new Promise(r=>setTimeout(r,slow));await route.continue();});
 await page.goto(process.env.OPENMAGIA_TEST_URL || 'http://127.0.0.1:18730');await page.waitForFunction(()=>typeof state!=='undefined'&&state?.media?.length);await page.evaluate(()=>setHubView('editor'));
 const placed=await page.evaluate(async()=>{
  const tr=state.tracks.find(t=>t.kind==='video'),lane=document.querySelector('.tlane[data-track="'+tr.id+'"]');
  dragMedia=mediaById('voice');onLaneDrop({preventDefault(){},clientX:lane.getBoundingClientRect().left,dataTransfer:{getData(){return ''}}},tr,lane);dragMedia=null;
  await new Promise(r=>setTimeout(r,900));return state.tracks.find(t=>t.clips.some(c=>c.mediaId==='voice')).kind;
 });
 assert.equal(placed,'audio','a sound belongs on the Audio track');
 await page.evaluate(()=>{
  window.voiceClip=()=>state.tracks.flatMap(t=>t.clips).find(c=>c.mediaId==='voice');
  for(const t of state.tracks)for(const c of t.clips)c.muted=c.mediaId!=='voice';
  const voice=getAudioEl(mediaById('voice'),voiceClip().id),ear=window.ear=audioContext.createAnalyser();ear.fftSize=4096;audioGains[voice.dataset.audioKey].connect(ear);
  // Silence keeps the analyser running, so it never reports samples from the last play itself.
  const silence=audioContext.createConstantSource();silence.offset.value=0;silence.connect(ear);silence.start();const mute=audioContext.createGain();mute.gain.value=0;ear.connect(mute);mute.connect(audioContext.destination);
  const data=new Float32Array(4096);window.heard=[];
  setInterval(()=>{if(!playing)return;ear.getFloatTimeDomainData(data);let first=-1,last=-1,count=0;
   for(let i=1;i<data.length;i++)if(data[i-1]<0&&data[i]>=0){const at=i-1+data[i-1]/(data[i-1]-data[i]);if(first<0)first=at;else count++;last=at;}
   const silent=data.every(v=>Math.abs(v)<.01);
   heard.push({now:performance.now(),clock:playTime-voiceClip().start-data.length/2/audioContext.sampleRate,at:silent||count<3?null:(count*audioContext.sampleRate/(last-first)-200)/400});},25);
 });
 const listen=async(name,ms=2300)=>{
  await page.waitForTimeout(300); // the listener's own window of 85 ms must be past the last play
  await page.evaluate(()=>{heard.length=0;seekTo(0);window.pressed=performance.now();});await page.locator('#playBtn').click();await page.waitForTimeout(ms);
  const result=await page.evaluate(()=>{pause();const rows=heard.filter(r=>r.at!==null),usable=rows.filter(r=>r.clock>.1),off=usable.map(r=>r.clock-r.at);let back=0;for(let i=1;i<rows.length;i++)if(rows[i].at<rows[i-1].at-.03)back++;
   return {heard:rows.length,first:rows[0]?.at,wait:Math.round((rows[0]?.now||0)-pressed),worst:Math.max(...off.map(Math.abs)),back,reached:rows.at(-1)?.at};});
  console.log(name,JSON.stringify(result));
  assert(result.heard>20,'nothing was heard');assert(result.first<.25,'leftover sound came first');assert.equal(result.back,0,'the sound repeated');assert(result.worst<.06,'the sound left the playhead');assert(result.reached>1);
 };
 await listen('first play');await listen('second play');
 // The sound takes a while to arrive: the playhead waits, and nothing repeats.
 slow=500;await page.evaluate(()=>{for(const store of Object.values(soundStores))store.blocks.clear();});await listen('slow computer',2800);
 slow=0;await page.evaluate(()=>play());await page.waitForTimeout(700);
 const jump=await page.evaluate(async()=>{heard.length=0;seekTo(voiceClip().start+4);await new Promise(r=>setTimeout(r,700));pause();const row=heard.at(-1);return {at:row.at,clock:row.clock};});
 console.log('jump while playing',JSON.stringify(jump));assert(jump.at>4&&Math.abs(jump.at-jump.clock)<.06);
 // Faster by a quarter: the steadily rising pitch is kept, so it rises 1.25 times as fast.
 const fast=await page.evaluate(async()=>{const c=voiceClip();c.speed={start:1.25,end:1.25,from:c.in,to:c.out};const rows=[],voice=getAudioEl(mediaById('voice'),c.id);audioGains[voice.dataset.audioKey].connect(ear);
  for(let play_=0;play_<2;play_++){await new Promise(r=>setTimeout(r,300));heard.length=0;seekTo(0);play();await new Promise(r=>setTimeout(r,1800));pause();rows.push(heard.filter(r=>r.at!==null&&r.clock>.3).map(r=>Math.abs(r.clock*1.25-r.at)));}
  delete c.speed;return rows.map(r=>({heard:r.length,worst:Math.max(...r)}));});
 console.log('changed speed',JSON.stringify(fast));for(const row of fast){assert(row.heard>15);assert(row.worst<.12);}
 assert.deepEqual(errors,[]);await browser.close();
})().catch(e=>{console.error(e);process.exit(1);});
