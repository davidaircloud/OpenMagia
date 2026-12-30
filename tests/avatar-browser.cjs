// Avatar composer in the real UI.
// Run: OPENMAGIA_TEST_SPEECH=1 python3 tests/editor_fixture_server.py, then node tests/avatar-browser.cjs
const { chromium } = require('playwright'), assert = require('assert');
const shots = process.env.AVATAR_SHOTS;
(async () => {
  const browser = await chromium.launch(), page = await browser.newPage({ viewport: { width: 1440, height: 1100 }, deviceScaleFactor: 2 }); page.setDefaultTimeout(10000);
  const errors = []; page.on('pageerror', error => errors.push(error.message));
  const shot = async name => { if (shots) { await page.waitForTimeout(400); await page.screenshot({ path: shots + '/' + name + '.png' }); } };
  await page.goto('http://127.0.0.1:18730'); await page.waitForFunction(() => typeof state !== 'undefined' && state && engine?.avatar);
  await page.evaluate(() => { setHubView('editor'); setInspectorTab('generate'); });
  await page.selectOption('#genType', 'avatar');
  assert.equal(await page.textContent('#genBtn span'), 'Generate avatar'); await shot('0-empty');
  await page.click('#genBtn'); await page.waitForTimeout(200);
  assert.equal(await page.evaluate(() => state.scenes.length), 0, 'a portrait is required');
  await page.click('#avatarPortraitBtn'); await page.click('[data-media-card="portrait"]');
  await page.click('#avatarSourceApply'); await page.waitForFunction(() => document.activeElement === document.querySelector('#avatarPermission'));
  assert.equal(await page.evaluate(() => avatarPortrait.id), '', 'permission is required');
  await page.check('#avatarPermission'); await shot('1-portrait'); await page.click('#avatarSourceApply');
  await page.click('#avatarVoiceBtn'); await page.click('[data-media-card="voice"]'); await page.click('#avatarSourceApply');
  assert.deepEqual(await page.locator('#avatarGenerationControls .referenceChip span').allTextContents(), ['My presenter', 'My voice memo']);
  await page.waitForTimeout(3200); await shot('2-ready');
  await page.click('#genBtn');
  await page.waitForFunction(() => state.media.some(m => m.generation?.type === 'avatar' && m.status === 'ready'), null, { timeout: 20000 });
  await page.evaluate(() => { const clip = state.tracks.flatMap(t => t.clips).find(c => mediaById(c.mediaId)?.generation?.type === 'avatar'); sel = { type: 'clip', id: clip.id }; setInspectorTab('inspect'); renderInspector(); });
  await page.waitForSelector('text=Generation details'); await shot('3-properties');
  await page.evaluate(() => setInspectorTab('generate'));
  await page.click('#avatarModelBtn'); await page.waitForSelector('.pickerRow:has-text("LongCat Avatar")'); await page.keyboard.press('Escape');
  await page.evaluate(() => setHubView('settings')); await page.waitForSelector('.managedModelRow:has-text("LongCat Avatar")');
  assert.deepEqual(errors, []); await browser.close(); console.log('Avatar browser checks passed');
})().catch(error => { console.error(error); process.exit(1); });
