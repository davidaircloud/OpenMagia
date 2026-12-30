// Inspector header and details, "Run same with" for pictures, and export options.
// Run: OPENMAGIA_TEST_INSPECTOR=1 python3 tests/editor_fixture_server.py, then node tests/inspector-details-browser.cjs
const { chromium } = require('playwright'), assert = require('assert');
const shots = process.env.INSPECTOR_SHOTS;
(async () => {
  const browser = await chromium.launch(), page = await browser.newPage({ viewport: { width: 1440, height: 1000 }, deviceScaleFactor: 1 }); page.setDefaultTimeout(8000);
  const errors = []; page.on('pageerror', error => errors.push(error.message));
  const shot = async name => { if (shots) await page.screenshot({ path: shots + '/' + name + '.png' }); };
  await page.goto('http://127.0.0.1:18730'); await page.waitForFunction(() => typeof state !== 'undefined' && state && engine?.qwen_image?.ready);
  const pick = async item => { await page.evaluate(item => { setHubView('editor'); setInspectorTab('inspect'); select(item); }, item); };
  await pick({ type: 'media', id: 'still' });
  const text = await page.innerText('#inspBody');
  assert(!/media asset|import|generated\b/i.test(text), text);
  assert.equal(await page.inputValue('.inspectorTitle input'), 'Maya portrait');
  assert.equal(await page.locator('#inspBody input').count(), 1, 'the name appears once');
  assert(text.includes('A friendly presenter in soft window light') && text.includes('MiniMax H3 Images') && text.includes('44'), text);
  await shot('1-image');
  await page.click('text=Run same with Qwen-Image-2.1-Turbo');
  await page.waitForFunction(() => engine.image_model === 'qwen-image' && genPrompt.value);
  assert.deepEqual(await page.evaluate(() => [genType.value, genPrompt.value, genSeed.value, genAspect.value, genResolution.value]), ['image', 'A friendly presenter in soft window light', '44', '16:9', 'native']);
  await shot('2-image-other-model');
  await pick({ type: 'media', id: 'm' });
  await page.waitForSelector('text=Run same with FastVideo'); await shot('3-video');
  await page.click('text=Run same with FastVideo');
  await page.waitForFunction(() => engine.h3_backend === 'fastvideo' && genPrompt.value.startsWith('A paper boat'));
  assert.deepEqual(await page.evaluate(() => [genType.value, genSeed.value, genFrames.value, genAudioMode.value, [...selRefs].join()]), ['video', '7', '120', 'silent', 'still']);
  assert.equal(await page.evaluate(() => state.scenes.length), 0, 'nothing starts by itself');
  await pick({ type: 'clip', id: 'c' });
  await page.evaluate(() => $('[data-clip-tab="clip"]').click());
  assert.equal(await page.locator('.clipInspectorPanel[data-clip-panel="clip"] .inspectorTitle').count(), 1);
  assert(!(await page.innerText('#inspBody')).includes('Burn'), 'burning in is an export choice'); await shot('4-clip');
  await page.fill('.inspectorTitle input', 'Boat'); await page.keyboard.press('Enter'); await page.waitForFunction(() => mediaById('m').name === 'Boat');
  // Export asks only when there are subtitles.
  let exports = 0; await page.route('**/api/export', route => { exports++; route.fulfill({ status: 500, contentType: 'application/json', body: '{"error":"test"}' }); });
  await page.evaluate(() => { const clip = findClip('c'); clip.subtitles = false; captionView.cues = []; });
  await page.click('#exportBtn'); await page.waitForTimeout(150); assert.equal(exports, 1); assert.equal(await page.isVisible('#exportMenu'), false);
  await page.evaluate(() => { findClip('c').subtitles = true; });
  await page.waitForFunction(() => !exportBtn.disabled); await page.click('#exportBtn'); assert.equal(await page.isVisible('#exportMenu'), true); assert.equal(exports, 1);
  assert.equal(await page.evaluate(() => state.subtitle_burn_in), undefined);
  await page.click('#exportMenu .switch'); await page.waitForFunction(() => state.subtitle_burn_in === true); await shot('5-export');
  await page.keyboard.press('Escape'); assert.equal(await page.isVisible('#exportMenu'), false);
  await page.click('#exportBtn'); await page.click('#exportNow'); await page.waitForTimeout(150); assert.equal(exports, 2);
  if (shots) for (const theme of ['light', 'studio']) { await page.evaluate(theme => { document.documentElement.dataset.theme = theme; }, theme); await pick({ type: 'media', id: 'still' }); await page.click('#exportBtn'); await shot('6-' + theme); await page.keyboard.press('Escape'); }
  assert.deepEqual(errors, []); await browser.close(); console.log('Inspector details checks passed');
})().catch(error => { console.error(error); process.exit(1); });
