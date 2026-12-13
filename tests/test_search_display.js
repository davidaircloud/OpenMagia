// Run with node tests/test_search_display.js.
// Milestone 5 display normalization (native-review P2): every ranked search
// match type must produce a readable label and group with no "undefined"/
// "null" text, whatever fields the server row carries.
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const source = fs.readFileSync(require('node:path').join(__dirname, '../app.js'), 'utf8');

const start = source.indexOf('// [search-display] start');
const end = source.indexOf('// [search-display] end');
assert.ok(start > 0 && end > start, 'search-display block not found in app.js');
const context = vm.createContext({});
vm.runInContext(source.slice(start, end), context);
const { searchResultGroup, searchResultLabel } = context;

const clean = (s) => {
  assert.ok(!/undefined|null|NaN/.test(String(s)), 'label leaks a missing field: ' + s);
  assert.ok(String(s).trim().length > 0, 'label is empty');
};

// 1. The exact native-review shape: a media hit whose row carries only the
// FTS fields used to render "undefined · exact 2.0".
const mediaRow = { sourceType: 'media', refId: 'm9', text: 'Video0' };
assert.equal(searchResultGroup(mediaRow), 'Media');
clean(searchResultLabel(mediaRow));
assert.equal(searchResultLabel(mediaRow), 'Video0');
// with the server's display field it is even better:
clean(searchResultLabel({ sourceType: 'media', refId: 'm9', text: 'Video0', name: 'clip.mp4' }));
assert.equal(searchResultLabel({ sourceType: 'media', refId: 'm9', text: 'Video0', name: 'clip.mp4' }), 'clip.mp4');

// 2. Cue hit: time + text.
const cue = { sourceType: 'cue', refId: 'c1', text: 'hola mundo', start: 1.25, end: 3 };
assert.equal(searchResultGroup(cue), 'Subtitles');
assert.equal(searchResultLabel(cue), '1.3s · hola mundo');
clean(searchResultLabel({ sourceType: 'cue', refId: 'c2', start: 0 }));

// 3. Clip hit: track · media · time; missing mediaName falls back.
const clip = { sourceType: 'clip', refId: 'k1', trackName: 'Video 1', mediaName: 'a.mp4', start: 4 };
assert.equal(searchResultGroup(clip), 'Timeline');
assert.equal(searchResultLabel(clip), 'Video 1 · a.mp4 · 4.0s');
clean(searchResultLabel({ sourceType: 'clip', refId: 'k2', start: 2 }));

// 4. Transcript hit: media name (when known) + description text.
const tr = { sourceType: 'transcript', refId: 'desc:m3', mediaName: 'interview.mp4', text: 'spoken phrase here' };
assert.equal(searchResultGroup(tr), 'Media');
assert.equal(searchResultLabel(tr), 'interview.mp4 · spoken phrase here');
clean(searchResultLabel({ sourceType: 'transcript', refId: 'desc:m4' }));

// 5. Visual hit (milestone 5 visual channel): media · descriptor · time.
const vis = { sourceType: 'visual', refId: 'm5', mediaName: 'drone.mp4', text: 'dominant red · bright', start: 0, matchType: 'visual' };
assert.equal(searchResultGroup(vis), 'Visual');
clean(searchResultLabel(vis));
assert.ok(searchResultLabel(vis).startsWith('drone.mp4 · dominant red'));
clean(searchResultLabel({ sourceType: 'visual', refId: 'm6' }));

// 6. Unknown/future sourceTypes still render something sane.
clean(searchResultLabel({ sourceType: 'future', refId: 'x1', text: 'hey' }));
assert.equal(searchResultGroup({ sourceType: 'future' }), 'Results');

console.log('test_search_display.js: OK');