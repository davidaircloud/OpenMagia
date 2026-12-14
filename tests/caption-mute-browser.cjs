const assert=require('node:assert/strict');
const {chromium}=require(process.env.OPENMAGIA_PLAYWRIGHT||'playwright');

(async()=>{
 const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true});
 try{
  const page=await browser.newPage();
  await page.goto('http://127.0.0.1:18730');
  await page.waitForFunction(()=>typeof state!=='undefined'&&state?.media?.length);
  await page.evaluate(async()=>{
   setHubView('editor');
   await captionEdit({action:'create',clip_ids:['c'],mode:'editorial',text:'Caption survives audio mute'});
   select({type:'clip',id:'c'});
  });
  await page.locator('.videoWave svg').first().waitFor({state:'attached'});
  await page.locator('.togglerow').filter({hasText:'Mute clip audio'}).locator('.switch').click();
  await page.waitForFunction(()=>findClip('c').muted&&captionView.cues.length===1);
  await page.locator('.captionCue').filter({hasText:'Caption survives audio mute'}).waitFor();
  assert.match(await page.evaluate(async()=>(await editorTool('subtitles',{format:'srt'})).text),/Caption survives audio mute/);
  await page.getByRole('tabpanel',{name:'Clip'}).getByRole('button',{name:'Detach audio',exact:true}).click();
  await page.waitForFunction(()=>findClip('c').detached);
  assert(await page.evaluate(()=>findClip(findClip('c').audioClipId).start===findClip('c').start));
  await page.locator('.captionCue').first().click();
  await page.getByRole('button',{name:'Bold',exact:true}).click();
  await page.getByRole('button',{name:'Bold',exact:true,pressed:true}).waitFor();
  await page.getByRole('button',{name:'Detach caption',exact:true}).click();
  await page.waitForFunction(()=>captionView.cues.length===1&&!captionView.cues[0].binding);
  assert.equal(await page.evaluate(()=>captionView.cues[0].end),4);
  console.log('Audio mute preserves caption lane and SRT, waveforms render, and both detach actions work.');
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
