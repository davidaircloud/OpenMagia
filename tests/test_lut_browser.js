// Run with node tests/test_lut_browser.js — browser-side LUT parity checks
// (parse + trilinear sampling) extracted from app.js into a VM.
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const source = fs.readFileSync(require('node:path').join(__dirname, '../app.js'), 'utf8');
const context = vm.createContext({
  clamp: (v, a, b) => Math.max(a, Math.min(b, v)),
  console,
});
const block = source.slice(source.indexOf('function parseCube('), source.indexOf('function clipLut('));
assert.ok(block.length > 100, 'LUT helpers must exist in app.js');
vm.runInContext(block, context);

// identity LUT of size 2
const ident = (() => {
  const lines = ['LUT_3D_SIZE 2'];
  for (let b = 0; b < 2; b++) for (let g = 0; g < 2; g++) for (let r = 0; r < 2; r++)
    lines.push([r, g, b].map(v => v.toFixed(4)).join(' '));
  return lines.join('\n');
})();
const cube = context.parseCube(ident);
assert.equal(cube.size, 2);
const sample = context.lutSampleCube(cube, 0.25, 0.5, 1);
assert.equal(JSON.stringify(sample.map(v => Math.round(v * 1000) / 1000)), '[0.25,0.5,1]');

// trilinear midpoint between two grids matches the average
const two = (() => {
  const lines = ['LUT_3D_SIZE 2'];
  lines.push('0 0 0', '1 0 0', '0 1 0', '1 1 0', '0 0 1', '1 0 1', '0 1 1', '1 1 1');
  return lines.join('\n');
})();
const cube2 = context.parseCube(two);
const mid = context.lutSampleCube(cube2, 0.5, 0, 0);
assert.equal(JSON.stringify(mid.map(v => Math.round(v * 1000) / 1000)), '[0.5,0,0]');

// malformed cubes throw with clear messages
assert.throws(() => context.parseCube('LUT_3D_SIZE 2\n0 0 0\n'), /incomplete/);
assert.throws(() => context.parseCube('LUT_3D_SIZE 99\n'), /unsupported/);
assert.throws(() => context.parseCube(''), /size/);

// clipLut/hasLut honor strength (drawClipCover routes strength-0 LUT clips
// through the native fast path again)
const lutBlock = source.slice(source.indexOf('function clipLut('), source.indexOf('function ensureLut('));
vm.runInContext(lutBlock, context);
assert.equal(context.hasLut({color: {lut: {file: 'luts/a.cube', strength: 0.5}}}), true);
assert.equal(context.hasLut({color: {lut: {file: 'luts/a.cube', strength: 0}}}), false);
assert.equal(context.hasLut({color: {}}), false);
assert.equal(context.hasLut({}), false);
console.log('Browser LUT parsing/sampling checks passed.');