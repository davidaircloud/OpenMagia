// The explainer storyboard: readable plan, one button for the next step, and the skill that opens it.
const {chromium}=require(process.env.OPENMAGIA_PLAYWRIGHT||'playwright');const assert=require('node:assert/strict');
(async()=>{const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true});try{
const page=await browser.newPage({viewport:{width:1500,height:1000}}),errors=[];page.on('pageerror',e=>errors.push(e.message));
await page.goto('http://127.0.0.1:18730/');await page.waitForFunction(()=>window.state||typeof state!=='undefined'&&state);
await page.evaluate(async()=>{const before=await editorTool('inspect');const plan=await editorTool('explainer-propose',{revision:before.revision,title:'Why ships float',scenes:[
 {say:'Why does a heavy steel ship float, while a tiny coin sinks?',show:'A huge cargo ship glides past a harbour wall',layout:'together'},
 {say:'A ship is mostly air, so it pushes away a lot of water.',show:'Looking down into a hollow hull',layout:'corner'},
 {say:'So it is the shape that decides. Try it with foil tonight.',layout:'presenter'}]});
 await editorTool('chat-apply',{id:plan.proposal.id});await refresh(true);openStoryboard();});
await page.getByRole('button',{name:'Next step',exact:true}).waitFor();
assert.equal(await page.locator('.lessonField textarea').count(),5);assert.equal(await page.locator('.lessonSteps li').count(),5);
assert.equal(await page.getByLabel('The presenter says').first().inputValue(),'Why does a heavy steel ship float, while a tiny coin sinks?');
assert.equal(await page.locator('.productionCast').isVisible(),false);assert.equal(await page.getByText('Approve scene text').count(),0);
if(process.env.SHOT)await page.screenshot({path:process.env.SHOT+'-board.png'});
await page.getByLabel('Layout').nth(1).selectOption('full');await page.waitForFunction(()=>state.productionBoard.scenes[1].layout==='full');
await page.getByLabel('The presenter says').first().fill('Why do ships float?');await page.getByLabel('The presenter says').first().blur();await page.waitForFunction(()=>state.productionBoard.scenes[0].say==='Why do ships float?');
await page.getByRole('button',{name:'Next step',exact:true}).click();await page.locator('#timelineMagiaSheet.on').waitFor();
await page.waitForFunction(()=>{const s=magiaChatSession();return !s.busy&&s.messages.at(-1)?.role==='assistant';});
assert.match(await page.evaluate(()=>magiaChatSession().messages.at(-1).content),/voice|VoxCPM2/i);
if(process.env.SHOT)await page.screenshot({path:process.env.SHOT+'-step.png'});
await page.evaluate(async()=>{closeTimelineMagia();closeStoryboard();await loadSkillCatalog?.();const skill=SKILL_CATALOG.find(s=>s.id==='avatar-explainer');await openSkillDetail(skill);});
await page.locator('#useSkillBtn').waitFor();assert.match(await page.locator('.skillSpec').textContent(),/Write the script first/);
if(process.env.SHOT)await page.screenshot({path:process.env.SHOT+'-skill.png'});
await page.locator('#useSkillBtn').click();assert.match(await page.locator('#magiaChatInput').inputValue(),/explainer with a presenter about/);
assert.deepEqual(errors,[]);console.log('explainer browser test passed');
}finally{await browser.close();}})().catch(e=>{console.error(e);process.exit(1);});
