// Run against the disposable editor_fixture_server.py.
const {chromium}=require(process.env.OPENMAGIA_PLAYWRIGHT||'playwright');
const assert=require('node:assert/strict');
(async()=>{
 const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true});
 try{
  const page=await browser.newPage({viewport:{width:1500,height:1000}}),errors=[];page.on('pageerror',e=>errors.push(e.message));page.setDefaultTimeout(5000);
  await page.goto(process.env.OPENMAGIA_TEST_URL||'http://127.0.0.1:18730');await page.waitForFunction(()=>typeof state!=='undefined'&&state?.media?.length);
  await page.evaluate(async()=>{await api('/api/clips/c',{method:'PUT',body:{keyframes:null,transformLayers:[],transition:{items:[]}}});await refresh(true);setHubView('editor');select({type:'clip',id:'c'});});
  await page.locator('[data-clip-tab="animate"]').click();
  assert.equal(await page.locator('.keyframeField').count(),0);
  await page.getByRole('button',{name:'+ Add animation',exact:true}).click();
  await page.getByRole('button',{name:'Zoom & position',exact:true}).click();
  await page.waitForSelector('.keyframePoint');
  assert.equal(await page.locator('.transformKeyframeHead label').first().textContent(),'Animation 1');
  assert.equal(await page.locator('.keyframePoint').count(),2);
  await page.getByRole('button',{name:'+ Add animation',exact:true}).click();
  await page.getByRole('button',{name:'Zoom & position',exact:true}).click();
  await page.waitForFunction(()=>document.querySelectorAll('.keyframeField').length===2);
  assert.deepEqual(await page.locator('.transformKeyframeHead label').allTextContents(),['Animation 1','Animation 2']);
  await page.getByRole('switch',{name:'Enable animation 2',exact:true}).click();
  await page.waitForFunction(()=>document.querySelectorAll('.keyframePoint').length===2);
  await page.getByRole('button',{name:'Remove animation 2',exact:true}).click();
  await page.waitForFunction(()=>document.querySelectorAll('.keyframeField').length===1);
  await page.evaluate(()=>seekTo(1));
  await page.getByRole('button',{name:'◇ Add keyframe',exact:true}).click();
  await page.waitForFunction(()=>document.querySelectorAll('.keyframePoint').length===3);
  const icon=await page.locator('.keyframeRemove').first().evaluate(node=>{const s=getComputedStyle(node),p=getComputedStyle(node,'::before');return {display:s.display,align:s.alignItems,justify:s.justifyItems,width:p.width,height:p.height,mask:p.maskImage};});
  assert(['grid','inline-grid'].includes(icon.display));assert.equal(icon.align,'center');assert.equal(icon.justify,'center');assert.equal(icon.width,'12px');assert(icon.mask.includes('data:image/svg+xml'));
  await page.getByRole('button',{name:'Remove keyframe 2',exact:true}).click();
  await page.waitForFunction(()=>document.querySelectorAll('.keyframePoint').length===2);
  await page.screenshot({path:'/tmp/openmagia-animate-controls.png'});
  await page.getByRole('button',{name:'Remove animation 1',exact:true}).click();
  await page.waitForFunction(()=>document.querySelectorAll('.keyframeField').length===0);
  assert.equal(await page.locator('[data-clip-tab="transitions"]').count(),0);
  await page.getByRole('button',{name:'+ Add animation',exact:true}).click();
  await page.getByRole('button',{name:'Fade',exact:true}).click();
  await page.waitForFunction(()=>transitionItems(findClip('c')).some(item=>item.type==='fade'));
  await page.getByRole('switch',{name:'Enable fade transition',exact:true}).waitFor({state:'visible'});
  const centered=await page.locator('.keyframeRemove').first().evaluate(node=>{const b=getComputedStyle(node),p=getComputedStyle(node,'::before');return {x:parseFloat(p.left),y:parseFloat(p.top),width:node.clientWidth,height:node.clientHeight,transform:p.transform};});
  assert(Math.abs(centered.x-centered.width/2)<1);assert(Math.abs(centered.y-centered.height/2)<1);
  await page.screenshot({path:'/tmp/openmagia-unified-animate.png'});
  assert.deepEqual(errors,[]);console.log('Animation numbering, enable/pause, stacking, keyframe add/remove and centered shared cross passed.');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
