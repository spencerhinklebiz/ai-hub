const test = require('node:test');
const assert = require('node:assert');
const { Crowd, minimumSpanningTree, constellationName } = require('../lib/crowd.js');

test('energy rises with shaking and decays slowly afterwards', () => {
  const c = new Crowd();
  let t = 1000;
  for (let i = 0; i < 5; i++) c.join('p' + i, t);
  c.tick(t);
  for (let k = 0; k < 40; k++) {
    t += 50;
    for (let i = 0; i < 5; i++) c.input('p' + i, { type: 'motion', x: 0.5, y: -0.2, shake: 1 }, t);
    c.tick(t);
  }
  const high = c.tick(t).energy;
  assert.ok(high > 0.6, `high ${high}`);
  for (let k = 0; k < 20; k++) {
    t += 50;
    for (let i = 0; i < 5; i++) c.input('p' + i, { type: 'motion', x: 0, y: 0, shake: 0 }, t);
    c.tick(t);
  }
  const later = c.tick(t).energy;
  assert.ok(later < high && later > high * 0.4, `decayed to ${later}`);
});

test('simultaneous taps from different phones form a named constellation', () => {
  const c = new Crowd();
  const t = 5000;
  [['a', 0.5, 0.5], ['b', 0.55, 0.52], ['c', 0.48, 0.6], ['d', 0.6, 0.45]].forEach(([id, x, y]) => c.input(id, { type: 'pos', x, y }, t - 100));
  c.input('a', { type: 'tap' }, t);
  c.input('b', { type: 'tap' }, t + 80);
  assert.strictEqual(c.tick(t + 90).constellations.length, 0, 'two phones are not enough');
  c.input('c', { type: 'tap' }, t + 150);
  c.input('d', { type: 'tap' }, t + 380); // joins while the constellation is still forming
  const s = c.tick(t + 400);
  assert.strictEqual(s.constellations.length, 1);
  assert.deepStrictEqual(s.constellations[0].ids.slice().sort(), ['a', 'b', 'c', 'd']);
  assert.strictEqual(s.constellations[0].edges.length, 3);
  assert.match(s.constellations[0].name, /^[A-Z][a-z]+, the /);
});

test('phones far apart in the room do not join, even tapping together', () => {
  const c = new Crowd();
  [['a', 0.05, 0.1], ['b', 0.9, 0.9], ['c', 0.1, 0.9]].forEach(([id, x, y]) => c.input(id, { type: 'pos', x, y }, 0));
  ['a', 'b', 'c'].forEach((id, i) => c.input(id, { type: 'tap' }, 1000 + i * 20));
  assert.strictEqual(c.tick(1100).constellations.length, 0);
});

test('a busy room keeps at most five constellations', () => {
  const c = new Crowd();
  let t = 0;
  for (let g = 0; g < 8; g++) {
    const ids = [0, 1, 2].map((i) => `g${g}-${i}`);
    ids.forEach((id, i) => c.input(id, { type: 'pos', x: 0.1 * g + 0.01 * i, y: 0.5 }, t));
    ids.forEach((id) => c.input(id, { type: 'tap' }, t));
    t += 4000;
  }
  assert.strictEqual(c.tick(t).constellations.length, 5);
});

test('taps far apart in time do not form a constellation', () => {
  const c = new Crowd();
  ['a', 'b', 'c'].forEach((id) => c.input(id, { type: 'pos', x: 0.5, y: 0.5 }, 0));
  c.input('a', { type: 'tap' }, 1000);
  c.input('b', { type: 'tap' }, 1500);
  c.input('c', { type: 'tap' }, 1900);
  assert.strictEqual(c.tick(1950).constellations.length, 0);
});

test('hums are snapped to the scale and become a chord', () => {
  const c = new Crowd({ root: 2, scale: 'minorPent' });
  const t = 100;
  c.input('a', { type: 'pitch', hz: 147, confidence: 0.9 }, t); // D3
  c.input('b', { type: 'pitch', hz: 176, confidence: 0.9 }, t); // F3
  c.input('c', { type: 'pitch', hz: 222, confidence: 0.9 }, t); // A3
  const s = c.tick(t + 10);
  assert.strictEqual(s.voices.length, 3);
  assert.strictEqual(s.chord.name, 'Dm');
});

test('crowd heart rate is the median of fresh readings', () => {
  const c = new Crowd();
  [62, 70, 88, 140].forEach((b, i) => c.input('h' + i, { type: 'bpm', bpm: b, confidence: 0.8 }, 10));
  c.input('bad', { type: 'bpm', bpm: 300 }, 10);
  assert.strictEqual(c.tick(20).bpm, 79);
});

test('birthdays become signs and the sign cycle visits signs in the room', () => {
  const c = new Crowd({ signHoldMs: 1000 });
  c.input('a', { type: 'birthday', month: 3, day: 25 }, 0); // Aries 0
  c.input('b', { type: 'birthday', month: 8, day: 10 }, 0); // Leo 4
  c.startSignCycle(0);
  const s0 = c.tick(100);
  assert.deepStrictEqual(s0.signs.filter((n) => n > 0).length, 2);
  assert.strictEqual(s0.currentSign, 0);
  assert.strictEqual(c.tick(1100).currentSign, 4);
  assert.strictEqual(c.tick(2100).currentSign, 0);
});

test('idle phones drop out', () => {
  const c = new Crowd({ idleMs: 1000 });
  c.join('a', 0);
  assert.strictEqual(c.tick(500).count, 1);
  assert.strictEqual(c.tick(2000).count, 0);
});

test('spanning tree and names are deterministic', () => {
  const e = minimumSpanningTree([{ x: 0, y: 0 }, { x: 1, y: 0 }, { x: 0.1, y: 0 }]);
  assert.deepStrictEqual(e, [[0, 2], [2, 1]]);
  assert.strictEqual(constellationName(['x', 'y']), constellationName(['y', 'x']));
});
