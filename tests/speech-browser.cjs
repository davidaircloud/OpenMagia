// Speech composer, model switching and "Run same with" in the real UI.
// Run: OPENMAGIA_TEST_SPEECH=1 python3 tests/editor_fixture_server.py, then node tests/speech-browser.cjs
const { chromium } = require('playwright'), assert = require('assert');
const shots = process.env.SPEECH_SHOTS;
(async () => {
  const browser = await chromium.launch(), page = await browser.newPage({ viewport: { width: 1440, height: 1100 }, deviceScaleFactor: 2 }); page.setDefaultTimeout(10000);
  const errors = []; page.on('pageerror', error => errors.push(error.message));
  const shot = async name => { if (shots) await page.screenshot({ path: shots + '/' + name + '.png' }); };
  const composer = () => page.evaluate(() => ({ script: speechScript.value, ...speechParams() }));
  await page.goto('http://127.0.0.1:18730'); await page.waitForFunction(() => typeof state !== 'undefined' && state && engine?.speech);
  await page.evaluate(() => { setHubView('editor'); setInspectorTab('generate'); });
  await page.selectOption('#genType', 'speech');
  assert.equal(await page.textContent('#speechModelBtn'), '▣ Models');
  assert.equal(await page.textContent('#genBtn span'), 'Generate speech');
  await page.fill('#speechScript', 'Welcome back to the workshop.');
  await page.click('#genBtn'); await page.waitForTimeout(200);
  assert.equal(await page.evaluate(() => state.scenes.length), 0, 'a voice is required');
  await page.click('#speechRecordingBtn'); await page.click('[data-media-card="voice"]');
  await page.click('#speechRecordingApply'); await page.waitForFunction(() => document.activeElement === document.querySelector('#speechPermission'));
  assert.equal(await page.evaluate(() => speechVoice.id), '', 'permission is required');
  await page.check('#speechPermission'); await page.waitForTimeout(400); await shot('0-recording'); await page.click('#speechRecordingApply');
  assert.equal(await page.inputValue('#speechTranscript'), 'Hello there');
  await page.fill('#speechDelivery', 'Excited, speaking fast'); await page.fill('#speechSeed', '7');
  await page.waitForTimeout(400); await shot('1-generate');
  await page.click('#genBtn');
  await page.waitForFunction(() => state.media.some(m => m.generation?.type === 'speech' && m.status === 'ready'), null, { timeout: 20000 });
  const before = await composer();
  await page.evaluate(() => { const clip = state.tracks.flatMap(t => t.clips).find(c => mediaById(c.mediaId)?.generation?.type === 'speech'); sel = { type: 'clip', id: clip.id }; setInspectorTab('inspect'); renderInspector(); });
  await page.waitForSelector('text=Run same with Qwen3-TTS');
  await page.waitForTimeout(3200); await shot('2-properties');
  // The composer may have moved on; the take's own settings must come back.
  await page.evaluate(() => { speechScript.value = 'Something else'; speechSeed.value = 1; });
  await page.click('text=Run same with Qwen3-TTS');
  await page.waitForFunction(() => engine.speech.active === 'qwen3-tts' && speechScript.value.startsWith('Welcome'));
  assert.deepEqual(await composer(), { ...before, speech_model: 'qwen3-tts' });
  assert.equal(await page.isDisabled('#speechDelivery'), true);
  assert.equal(await page.isVisible('#speechStepsRow'), false);
  assert.equal(await page.evaluate(() => state.scenes.length), 1, 'nothing starts by itself');
  await page.waitForTimeout(400); await shot('3-run-same');
  await page.click('#genBtn');
  await page.waitForFunction(() => state.media.filter(m => m.generation?.type === 'speech' && m.status === 'ready').length === 2, null, { timeout: 20000 });
  await page.click('#speechModelBtn'); await page.waitForSelector('.pickerRow'); await page.waitForTimeout(500); await shot('4-model-picker');
  await page.click('.pickerRow:has-text("VoxCPM2")'); await page.click('#pickerApply');
  await page.waitForFunction(() => engine.speech.active === 'voxcpm2');
  await page.click('#speechVoiceChip .referenceChip');
  assert.equal(await page.isVisible('#speechDescription'), true); assert.equal(await page.isVisible('#speechTranscript'), false);
  await page.waitForTimeout(3000); await shot('5-described-voice');
  await page.evaluate(() => setHubView('settings')); await page.waitForSelector('[data-use-speech-backend="qwen3-tts"]');
  await page.locator('[data-use-speech-backend="qwen3-tts"]').scrollIntoViewIfNeeded(); await shot('6-settings');
  await page.click('[data-use-speech-backend="qwen3-tts"]'); await page.waitForSelector('[data-use-speech-backend="voxcpm2"]');
  if (shots) for (const theme of ['light', 'studio']) {
    await page.evaluate(theme => { document.documentElement.dataset.theme = theme; setHubView('editor'); setInspectorTab('generate'); }, theme); await page.waitForTimeout(300); await shot('7-' + theme);
  }
  assert.deepEqual(errors, []); await browser.close(); console.log('Speech browser checks passed');
})().catch(error => { console.error(error); process.exit(1); });
