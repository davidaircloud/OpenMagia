// Run with node tests/test_filmstrip_mapping.js.
// Verifies milestone 1 client logic: trim/split source-time mapping, tile
// planning (narrow clips, zoom, scroll culling, visible-interval restriction)
// stale-response guards, and the plan-driven painter regression: after many
// cached timestamps from earlier zooms, a zoomed-out narrow clip must paint
// exactly one frame and wide views must paint only their planned slots.
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const source = fs.readFileSync(require('node:path').join(__dirname, '../app.js'), 'utf8');

const start = source.indexOf('const FILM_TILE_PX');
const end = source.indexOf('function scheduleFilmstrips(');
assert.ok(start > 0 && end > start, 'filmstrip block not found in app.js');
const block = source.slice(start, end);

function makeEl() {
  const layer = {
    dataset: {}, _imgs: [],
    classList: { add() {}, toggle() {} },
    set innerHTML(v) { this._html = v; if (v === '') this._imgs = []; },
    get innerHTML() { return this._html || ''; },
    appendChild(img) { this._imgs.push(img); },
  };
  return { isConnected: true, _layer: layer, querySelector: () => layer };
}

const requests = [];
const context = vm.createContext({
  pxPerSec: 10, LANE_OFFSET: 128,
  esc: s => String(s == null ? '' : s),
  document: { createElement: () => ({ style: {}, setAttribute() {} }) },
  api: (path, opts) => { requests.push(opts); return Promise.resolve(context.__next || { tiles: [], pending: 0 }); },
});
vm.runInContext(block, context);
const FILM_WIDTH = vm.runInContext('FILM_WIDTH', context);

// 1. Trim mapping: a timeline second maps through the clip trim window.
// Clip starts at timeline 2s with source trim in=3 out=15 (1:1 playback).
const clip = { id: 'c1', start: 2, in: 3, out: 15 };
assert.equal(context.clipSourceTime(clip, 5), 6);
assert.equal(context.clipSourceTime(clip, 2), 3);
// After a split, the second half maps its own window through the same rule.
const splitHalf = { id: 'c2', start: 8, in: 9, out: 15 };
assert.equal(context.clipSourceTime(splitHalf, 10.5), 11.5);

// 2. Bucket dedup: times within one 0.05s bucket collapse to one sample.
assert.equal(context.filmBucket(1.0), context.filmBucket(1.01));
assert.equal(context.filmBucket(1.0), context.filmBucket(1.02));
assert.notEqual(context.filmBucket(1.0), context.filmBucket(1.06));

// 3. Tile planning at 10px/s: a 12s clip spans 120px -> two 72px-target tiles
// whose centers map linearly across the whole source range.
const scroll = { scrollLeft: 0, clientWidth: 1000 };
const plan = context.filmstripPlan(clip, scroll);
assert.equal(plan.length, 2);
assert.ok(Math.abs(plan[0] - 6) < 1e-9, 'first tile center maps to source 6s');
assert.ok(Math.abs(plan[1] - 12) < 1e-9, 'second tile center maps to source 12s');
// Zoomed out below the narrow threshold shows exactly one frame.
context.pxPerSec = 3;
const narrow = context.filmstripPlan(clip, scroll);
assert.equal(narrow.length, 1);
assert.equal(narrow[0], 9);
// A clip fully left of the scroll window is culled.
context.pxPerSec = 10;
const scrolledPast = { scrollLeft: 500, clientWidth: 400 };
assert.equal(context.filmstripPlan(clip, scrolledPast), null);

// 4. Stale-response protection: a response arriving after a newer pass or
// after the clip element was rebuilt must not populate the shared cache.
(async () => {
  const media = { id: 'm1', kind: 'video', src: 'media/a.mp4' };
  const staleEl = makeEl();
  const token0 = vm.runInContext('filmstripReq', context);
  const inflight = context.fetchFilmstrip(staleEl, media, [1.0], [0, 2], token0, 0);
  vm.runInContext('filmstripReq += 1', context); // a newer pass began in flight
  await inflight;
  const staleStore = context.filmStripFor(media, FILM_WIDTH);
  assert.equal(staleStore.samples.size, 0);
  assert.equal(requests.length, 1);

  context.__next = { tiles: [{ t: 1, url: '/media/thumbs/strips/x.jpg' }], pending: 1 };
  const token = vm.runInContext('filmstripReq', context);
  const goodEl = makeEl();
  await context.fetchFilmstrip(goodEl, media, [1.0], [0, 2], token, 0);
  const store = context.filmStripFor(media, FILM_WIDTH);
  assert.equal(store.samples.get('1.000'), '/media/thumbs/strips/x.jpg');

  // Detached element (rebuilt by renderTimeline) is ignored as well.
  const gone = makeEl(); gone.isConnected = false;
  context.__next = { tiles: [{ t: 2, url: '/y.jpg' }], pending: 0 };
  await context.fetchFilmstrip(gone, media, [2.0], [0, 2], token, 0);
  assert.equal(store.samples.has('2.000'), false);

  // Cache reuse: the same bucket is served from the store without a request.
  const before = requests.length;
  await context.fetchFilmstrip(goodEl, media, [1.01], [0, 2], token, 0);
  assert.equal(requests.length, before);

  // 5. Regression (native review P1): many cached timestamps from earlier
  // zoom passes, then zoom-out. The real painter must draw only the planned
  // slots — one image for the narrow clip — regardless of cache history.
  {
    const zoomClip = { id: 'c3', start: 0, in: 0, out: 8 };
    const zs = context.filmStripFor({ id: 'm2', kind: 'video', src: 'media/b.mp4' }, FILM_WIDTH);
    for (let i = 0; i < 37; i++) {
      const t = i * 8 / 36;
      zs.samples.set((Math.round(t / 0.05) * 0.05).toFixed(3), '/s/' + i + '.jpg');
    }
    assert.equal(zs.samples.size, 37);
    context.pxPerSec = 0.5; // timeline zoomed far out -> 4px clip, narrow
    const zScroll = { scrollLeft: 0, clientWidth: 1000 };
    const zPlan = context.filmstripPlan(zoomClip, zScroll);
    assert.equal(zPlan.length, 1, 'narrow clip plans exactly one slot');
    assert.ok(Math.abs(zPlan[0] - 4) < 1e-9, 'narrow slot centers on the visible interval');
    const zoomEl = makeEl();
    const reqsBeforeZoom = requests.length;
    // Real fetch->paint path; every slot bucket is cached so no request fires.
    await context.fetchFilmstrip(zoomEl, { id: 'm2', kind: 'video', src: 'media/b.mp4' }, zPlan, [0, 8], vm.runInContext('filmstripReq', context), 0);
    assert.equal(requests.length, reqsBeforeZoom);
    assert.equal(zoomEl._layer._imgs.length, 1, 'zoom-out paints one frame, not all 37 cached samples');
    assert.equal(zoomEl._layer._imgs[0].src, '/s/18.jpg', 'the painted frame is the sample nearest the slot');
  }

  // 6. Visible-interval planning with bounded overscan + count bounded by the
  // plan, not the cache, then zoom back out and re-paint the same element.
  {
    const longClip = { id: 'c4', start: 0, in: 0, out: 40 };
    const ls = context.filmStripFor({ id: 'm3', kind: 'video', src: 'media/c.mp4' }, FILM_WIDTH);
    for (let i = 0; i < 100; i++) ls.samples.set((i * 40 / 99).toFixed(3), '/d/' + i + '.jpg');
    context.pxPerSec = 10;
    const lScroll = { scrollLeft: 228, clientWidth: 300 };
    const lPlan = context.filmstripPlan(longClip, lScroll);
    assert.equal(lPlan.length, 5, 'slot count follows the visible span, not the clip length');
    assert.ok(lPlan.every(t => t >= 2 - 1e-9 && t <= 40 + 1e-9), 'slots stay inside the visible interval + overscan');
    assert.ok(lPlan[0] > 2.5, 'no slots are planned in the culled region left of the view');
    const lEl = makeEl();
    context.paintFilmstrip(lEl, ls, [0, 40], lPlan);
    assert.equal(lEl._layer._imgs.length, 5, 'painted image count equals the plan, not the 100-sample cache');
    // Zoom back out to a narrow 40px view of the same clip: one frame again.
    context.pxPerSec = 1;
    const oPlan = context.filmstripPlan(longClip, { scrollLeft: 0, clientWidth: 1000 });
    assert.equal(oPlan.length, 1);
    assert.ok(Math.abs(oPlan[0] - 20) < 1e-9, 'source mapping after zoom-out still centers the trim window');
    context.paintFilmstrip(lEl, ls, [0, 40], oPlan); // same element re-painted in place
    assert.equal(lEl._layer._imgs.length, 1, 're-paint after zoom replaces, never appends, cached images');
    const idx = parseInt(lEl._layer._imgs[0].src.split('/')[2], 10);
    assert.ok(Math.abs(idx * 40 / 99 - 20) < 0.5, 'zoomed-out frame comes from the visible source region');
  }
  console.log('Filmstrip mapping, planning, stale-response and painter regression checks passed.');
})().catch(err => { console.error(err); process.exit(1); });