// Run with node tests/test_rate_mapping.js.
// Milestone 2 client logic: rate-curve source mapping shared with nle.py,
// inverse seeking for scrubbing, split rebasing, and filmstrip planning
// through the curve.
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const source = fs.readFileSync(require('node:path').join(__dirname, '../app.js'), 'utf8');

const start = source.indexOf('const RATE_MIN');
const end = source.indexOf('function filmstripPlan(');
assert.ok(start > 0 && end > start, 'rate mapping block not found in app.js');
const block = source.slice(start, end);
const context = vm.createContext({});
vm.runInContext(block, context);
const { clipSourceTime, clipTimelineAtSource, rateAt, rebaseRates } = context;

// 1. Empty rates keep the historic 1:1 mapping (no regression).
const plain = { id: 'a', start: 2, in: 3, out: 15 };
assert.equal(clipSourceTime(plain, 5), 6);
assert.equal(rateAt(plain, 1), 1);

// 2. Piecewise-linear curve integrates like nle._source_offset.
// 1x for 2s, ramp 1x->3x over the next 2s, then 3x.
const ramped = { id: 'b', start: 0, in: 0, out: 10, rates: [{ at: 0, rate: 1 }, { at: 2, rate: 1 }, { at: 4, rate: 3 }] };
assert.ok(Math.abs(clipSourceTime(ramped, 2) - 2) < 1e-9);
assert.ok(Math.abs(clipSourceTime(ramped, 4) - 6) < 1e-9);
assert.ok(Math.abs(clipSourceTime(ramped, 5) - 9) < 1e-9);
for (const t of [0, 1.3, 2, 3.7, 5, 9]) {
  assert.ok(Math.abs(clipTimelineAtSource(ramped, clipSourceTime(ramped, t)) - t) < 1e-6, 'inverse at ' + t);
}

// 3. Rate clamping matches server bounds.
const wild = { id: 'c', start: 0, in: 0, out: 10, rates: [{ at: 0, rate: 99 }, { at: 1, rate: -5 }] };
assert.ok(Math.abs(rateAt(wild, 0) - 8) < 1e-9); // RATE_MAX
assert.ok(Math.abs(rateAt(wild, 1) - 0.05) < 1e-9); // RATE_MIN

// 4. Split rebasing: the rejoined halves play identically.
const [first, second] = rebaseRates(ramped, 3);
assert.deepEqual(JSON.parse(JSON.stringify(first)), [{ at: 0, rate: 1 }, { at: 2, rate: 1 }]);
assert.equal(second[0].rate, 2); // rate at the cut (ramp midpoint)
assert.equal(second[1].at, 1);
const cutSource = clipSourceTime(ramped, 3);
const left = { id: 'l', start: 0, in: 0, out: cutSource, rates: first };
const right = { id: 'r', start: 3, in: cutSource, out: 10, rates: second };
for (const t of [0, 1, 2, 3, 6, 9.9]) {
  const joined = t >= 3 ? clipSourceTime(right, t) : clipSourceTime(left, t);
  assert.ok(Math.abs(joined - clipSourceTime(ramped, t)) < 1e-5, 'rejoin at ' + t);
}

// 5. Filmstrip planning maps tile centers through the curve.
const plan = (() => {
  // replicate filmstripPlan center mapping through the shared function
  const c = { id: 'd', start: 0, in: 0, out: 4, rates: [{ at: 0, rate: 1 }, { at: 4, rate: 3 }] };
  return [0.5, 3.5].map(t => clipSourceTime(c, t));
})();
assert.ok(plan[1] > plan[0] * 2, 'second half consumes source faster');

console.log('test_rate_mapping.js: all assertions passed');