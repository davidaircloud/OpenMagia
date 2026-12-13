// Run with node tests/test_transcribe_lifecycle.js.
// Milestone 4 job-lifecycle contract (round-11 native-review P1): the poll
// owns one job for its whole run regardless of subtitle-sheet visibility,
// a result that completes while the sheet is closed is stashed (never lost)
// and delivered on reopen, and every terminal state clears the active-job
// guard so a new transcription is not blocked.
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const source = fs.readFileSync(require('node:path').join(__dirname, '../app.js'), 'utf8');

const start = source.indexOf('// [transcribe-lifecycle] start');
const end = source.indexOf('// [transcribe-lifecycle] end');
assert.ok(start > 0 && end > start, 'transcribe-lifecycle block not found in app.js');
const context = vm.createContext({});
vm.runInContext(source.slice(start, end), context);
const { transcribeOnState, transcribeDoneMessage } = context;

const CUES = [{ start: 0, end: 1.4, text: 'hello' }, { start: 1.6, end: 3, text: 'world' }];
const PROVIDER = { command: 'whisper-cli' };
const done = { state: 'done', cues: CUES, provider: PROVIDER };

// 1. Non-terminal states keep polling (queued AND running), sheet open or not.
for (const sheetOpen of [true, false]) {
  for (const state of ['queued', 'running']) {
    const a = transcribeOnState('j1', 'j1', { state }, sheetOpen);
    assert.equal(a.kind, 'waiting', `${state} sheetOpen=${sheetOpen} must keep polling`);
  }
}

// 2. THE P1 REGRESSION: sheet closed while the job runs, then done.
//    Before the fix the poll returned and the completed cues were lost.
const stashed = transcribeOnState('j1', 'j1', done, false);
assert.equal(stashed.kind, 'stash', 'a job finishing with the sheet closed must be stashed, not dropped');
assert.deepEqual(stashed.cues, CUES);
assert.equal(stashed.provider, PROVIDER);
assert.match(stashed.message, /Transcribed 2 cues with whisper-cli/);

// 3. Same completion with the sheet open applies straight into review.
const applied = transcribeOnState('j1', 'j1', done, true);
assert.equal(applied.kind, 'apply');
assert.deepEqual(applied.cues, CUES);
assert.match(applied.message, /review, then Save/);

// 4. Superseded job ids (replaced or cleared) are inert in every state.
for (const st of [done, { state: 'error', error: 'x' }, { state: 'cancelled' }, { state: 'queued' }]) {
  assert.equal(transcribeOnState('old', 'new', st, true).kind, 'superseded');
  assert.equal(transcribeOnState('old', null, st, false).kind, 'superseded');
}

// 5. Terminal error/cancel produce a user message and (via the caller) clear
//    the active-job guard so startLocalTranscription is not blocked again.
const err = transcribeOnState('j1', 'j1', { state: 'error', error: 'whisper exploded' }, true);
assert.equal(err.kind, 'message');
assert.equal(err.text, 'whisper exploded');
const errNoMsg = transcribeOnState('j1', 'j1', { state: 'error' }, false);
assert.equal(errNoMsg.text, 'transcription failed');
const cancelled = transcribeOnState('j1', 'j1', { state: 'cancelled' }, false);
assert.equal(cancelled.kind, 'message');
assert.match(cancelled.text, /cancelled/i);

// 6. Done with a missing provider still renders an honest command-free message.
const noProvider = transcribeOnState('j1', 'j1', { state: 'done', cues: CUES }, true);
assert.match(noProvider.message, /with local provider/);
assert.ok(!/undefined|null|NaN/.test(noProvider.message), 'message leaks a missing field');

// 7. Static wiring checks: the poll loop must NOT abort on sheet visibility,
//    and openSubtitles must consume the stashed pending result.
const pollSrc = source.slice(source.indexOf('async function pollTranscribeJob'), source.indexOf('async function startLocalTranscription'));
assert.ok(!/classList\.contains\('on'\)\)\s*return/.test(pollSrc),
  'pollTranscribeJob still aborts when the sheet is closed (the P1 defect)');
const openSrc = source.slice(source.indexOf('async function openSubtitles'), source.indexOf('let subtitleSheetReturnFocus'));
assert.ok(openSrc.includes('subtitleTranscribePending'), 'openSubtitles does not deliver a stashed result');
assert.ok(openSrc.includes('subtitleTranscribeJob'), 'openSubtitles does not restore the running state on reopen');

console.log('test_transcribe_lifecycle.js: OK');
