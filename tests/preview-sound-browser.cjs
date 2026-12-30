// Run against tests/editor_fixture_server.py with OPENMAGIA_TEST_SPEECH=1; edits only its disposable project.
const {chromium}=require(process.env.OPENMAGIA_PLAYWRIGHT || 'playwright');
const assert=require('node:assert/strict');
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.OPENMAGIA_CHROME||'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--autoplay-policy=no-user-gesture-required']});
 const page=await browser.newPage({viewport:{width:1500,height:1000}});const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.goto(process.env.OPENMAGIA_TEST_URL || 'http://127.0.0.1:18730');await page.waitForFunction(()=>typeof state!=='undefined'&&state?.media?.length);await page.evaluate(()=>setHubView('editor'));
 const placed=await page.evaluate(async()=>{
  const tr=state.tracks.find(t=>t.kind==='video'),lane=document.querySelector('.tlane[data-track="'+tr.id+'"]');for(const t of state.tracks)for(const c of t.clips)c.muted=true;
  dragMedia=mediaById('voice');onLaneDrop({preventDefault(){},clientX:lane.getBoundingClientRect().left,dataTransfer:{getData(){return ''}}},tr,lane);dragMedia=null;
  await new Promise(r=>setTimeout(r,800));return state.tracks.find(t=>t.clips.some(c=>c.mediaId==='voice')).kind;
 });
 assert.equal(placed,'audio');
 const run=slow=>page.evaluate(async slow=>{
  const proto=HTMLMediaElement.prototype,native=Object.getOwnPropertyDescriptor(proto,'currentTime');let seeks=0;const heard=[];
  for(const t of state.tracks)for(const c of t.clips)if(c.mediaId!=='voice')c.muted=true;
  // A busy computer: every seek of a sound takes a while before anything is heard.
  Object.defineProperty(proto,'currentTime',{configurable:true,get(){return native.get.call(this)},set(v){native.set.call(this,v);if(this.tagName==='AUDIO'&&playing){seeks++;if(slow){this.playbackRate=0;const real=this.play;this.pause();this.play=()=>Promise.resolve();setTimeout(()=>{delete this.play;if(playing)this.play();},slow);}}}});
  seekTo(0);play();const el=()=>Object.values(audioEls).find(a=>a.dataset.mediaId==='voice');
  let gap=0;const started=performance.now();
  while(performance.now()-started<3500){await new Promise(requestAnimationFrame);heard.push(native.get.call(el()));if(performance.now()-started>1500){const c=state.tracks.flatMap(t=>t.clips).find(c=>c.mediaId==='voice');gap=Math.max(gap,Math.abs(playTime-c.start-native.get.call(el())));}}
  pause();Object.defineProperty(proto,'currentTime',native);
  let back=0;for(let i=1;i<heard.length;i++)if(heard[i]<heard[i-1]-.02)back++;
  return {seeks,back,gap,reached:heard.at(-1)};
 },slow);
 for(const slow of [0,400]){
  const result=await run(slow);console.log(JSON.stringify({slow,...result}));
  assert(result.seeks<=3,'the sound was restarted '+result.seeks+' times');assert(result.back<=1);assert(result.gap<.15);assert(result.reached>2);
 }
 assert.deepEqual(errors,[]);await browser.close();
})().catch(e=>{console.error(e);process.exit(1);});
