import test from 'node:test';
import assert from 'node:assert';
import fs from 'node:fs';
import { FixtureLibrary, Patch, decode, readChannels, shutterState, wheelTarget, powerEstimate, sanitiseProfile } from '../renderer/js/patch.js';
import { normaliseStages, defaultProjectorTargets } from '../renderer/js/stageLoader.js';

const lib = new FixtureLibrary(JSON.parse(fs.readFileSync(new URL('../data/fixture-library.json', import.meta.url))));
const stagesJson = JSON.parse(fs.readFileSync(new URL('../data/previz_stages.json', import.meta.url)));

test('loads all 64 stages with unique fixture ids per stage', () => {
  const { stages } = normaliseStages(stagesJson);
  assert.equal(stages.length, 64);
  for (const s of stages) {
    const ids = s.fixtures.map((f) => f.id);
    assert.equal(new Set(ids).size, ids.length, `${s.key} has duplicate fixture ids`);
    for (const f of s.fixtures) assert.ok(Array.isArray(f.pos) && f.pos.length === 3, `${s.key} ${f.id} position`);
  }
});

test('immersive stages: 6 for 60x40 and 4 for 100x60, nothing standing in the crowd, the full owned rig', () => {
  const { stages } = normaliseStages(stagesJson);
  const im = stages.filter((s) => s.group === 'Immersive (Dec 9)');
  assert.equal(im.length, 10);
  const ft = (m) => Math.round(m / 0.3048);
  assert.equal(im.filter((s) => ft(s.crowd.w) === 60 && ft(s.crowd.d) === 40).length, 6);
  assert.equal(im.filter((s) => ft(s.crowd.w) === 100 && ft(s.crowd.d) === 60).length, 4);
  for (const s of im) {
    const x1 = s.crowd.w / 2, y1 = -3.0480 - 1.4, y0 = y1 - s.crowd.d;
    const inCrowd = ([x, y]) => Math.abs(x) < x1 && y > y0 && y < y1;
    for (const p of s.posts) assert.ok(!inCrowd(p.base), `${s.key} post ${p.id} in the crowd`);
    const beams = s.fixtures.filter((f) => f.family === 'beam').length;
    assert.equal(beams, 8, `${s.key} beams`);
    assert.equal(s.fixtures.filter((f) => f.kind === '3BAT').length, 12, `${s.key} uplights`);
    assert.ok(s.parts && s.parts.own.length && s.parts.checks.length, `${s.key} parts`);
    assert.equal(s.projectors.length, 3, `${s.key} projectors`);
  }
});

test('in the round: DJ in the middle, crowd all round, nothing over the crowd, structure on every side', () => {
  const { stages } = normaliseStages(stagesJson);
  const rd = stages.filter((s) => s.group === 'In the round (Dec 11)');
  assert.equal(rd.length, 10);
  const ft = (m) => Math.round(m / 0.3048);
  assert.equal(rd.filter((s) => ft(s.crowd.w) === 60 && ft(s.crowd.d) === 40).length, 6);
  assert.equal(rd.filter((s) => ft(s.crowd.w) === 100 && ft(s.crowd.d) === 60).length, 4);
  for (const s of rd) {
    assert.ok(s.crowd.round, `${s.key} round`);
    assert.equal(s.riser.cx, 0); assert.equal(s.riser.cy, 0);
    const [kx, ky] = s.crowd.keep;
    const inCrowd = ([x, y]) => Math.abs(x) < s.crowd.w / 2 && Math.abs(y) < s.crowd.d / 2 && !(Math.abs(x) < kx && Math.abs(y) < ky);
    for (const p of s.posts) {
      assert.ok(!inCrowd(p.base), `${s.key} post ${p.id} in the crowd`);
      for (const [, g] of p.guys) assert.ok(!inCrowd(g), `${s.key} post ${p.id} guy in the crowd`);
    }
    const fabric = [...s.sails.flatMap((x) => x.corners), ...s.membranes.flatMap((m) => m.points.flat()),
      ...(s.scrim ? s.scrim.points.flat() : [])];
    for (const p of fabric) assert.ok(!inCrowd(p), `${s.key} fabric over the crowd at ${p}`);
    const octants = new Set(fabric.map(([x, y]) => Math.floor((Math.atan2(y, x) + Math.PI) / (Math.PI / 4)) % 8));
    assert.equal(octants.size, 8, `${s.key} surrounds the crowd`);
    for (const f of s.fixtures) assert.ok(!inCrowd(f.pos), `${s.key} ${f.id} in the crowd`);
    assert.equal(s.fixtures.filter((f) => f.family === 'beam').length, 8, `${s.key} beams`);
    assert.equal(s.fixtures.filter((f) => f.kind === '3BAT').length, 12, `${s.key} uplights`);
    assert.ok(s.parts && s.parts.own.length && s.parts.buy.length && s.parts.checks.length, `${s.key} parts`);
    assert.equal(s.projectors.length, 3, `${s.key} projectors`);
  }
});

test('the same role keeps the same id across stages (one patch for all)', () => {
  const { stages } = normaliseStages(stagesJson);
  const dec2 = stages.filter((s) => s.group.startsWith('New stages') && s.fixtures.some((f) => f.family === 'beam'));
  for (const s of dec2) {
    const beams = s.fixtures.filter((f) => f.family === 'beam').map((f) => f.id).sort();
    assert.deepEqual(beams, ['Beam A1', 'Beam A2', 'Beam A3', 'Beam A4', 'Beam B1', 'Beam B2', 'Beam B3', 'Beam B4'], s.key);
  }
});

test('every fixture kind has a default profile', () => {
  const { stages } = normaliseStages(stagesJson);
  const kinds = new Set(stages.flatMap((s) => s.fixtures.map((f) => f.kind)));
  for (const k of kinds) assert.ok(lib.get(lib.defaultFor(k)), `no profile for ${k}`);
});

test('auto-patch fills addresses without overlaps and rolls over to the next universe', () => {
  const { stages } = normaliseStages(stagesJson);
  const p = new Patch();
  const s = stages.find((x) => x.key === 'n01_corridor');
  p.autoPatch(s.fixtures, lib);
  assert.equal(p.conflicts(s.fixtures.map((f) => f.id), lib).size, 0);
  assert.deepEqual(p.get('Beam A1'), { panInvert: false, tiltInvert: false, panOffset: 0, tiltOffset: 0, profile: 'beam300-14ch-draft', universe: 1, address: 1, auto: true });
  const used = s.fixtures.reduce((n, f) => n + lib.get(p.get(f.id).profile).channels.length, 0);
  if (used > 512) assert.ok(p.universes(s.fixtures.map((f) => f.id)).length > 1);
  // patching another stage keeps the shared fixtures where they are
  const before = p.get('Beam A1').address;
  p.autoPatch(stages.find((x) => x.key === 'n03_canyon').fixtures, lib);
  assert.equal(p.get('Beam A1').address, before);
});

test('conflicts are found', () => {
  const p = new Patch();
  p.set('a', { profile: 'flood-rgbw-6ch-draft', universe: 1, address: 1 });
  p.set('b', { profile: 'flood-rgbw-6ch-draft', universe: 1, address: 4 });
  p.set('c', { profile: 'flood-rgbw-6ch-draft', universe: 2, address: 4 });
  assert.deepEqual([...p.conflicts(['a', 'b', 'c'], lib)].sort(), ['a', 'b']);
});

test('decodes a mover: 16-bit pan/tilt, inversion, wheel slot and shutter', () => {
  const prof = lib.get('beam300-14ch-draft');
  const entry = { universe: 1, address: 10, panInvert: false, tiltInvert: true };
  const buf = new Uint8Array(512);
  buf[9] = 128; buf[10] = 0;   // pan centre
  buf[11] = 192; buf[12] = 0;  // tilt 3/4
  buf[13] = 55;                // wheel: blue slot (50-59)
  buf[14] = 255;               // shutter open
  buf[15] = 200;               // dimmer
  const { vals } = readChannels(entry, prof, { 1: buf });
  const d = decode(prof, entry, vals);
  assert.ok(Math.abs(d.pan) < 0.01, `pan ${d.pan}`);
  assert.ok(Math.abs(d.tilt - -(192 * 256 / 65535 - 0.5) * 270) < 0.01, `tilt ${d.tilt}`);
  assert.equal(wheelTarget(prof, d.wheel).index, 5);
  assert.equal(shutterState(prof, d.shutter, 0), 1);
  assert.equal(shutterState(prof, 0, 0), 0);
  assert.ok(Math.abs(d.dimmer - 200 / 255) < 1e-9);
});

test('decodes an RGBW flood', () => {
  const prof = lib.get('flood-rgbw-6ch-draft');
  const entry = { universe: 2, address: 1 };
  const buf = new Uint8Array(512);
  buf.set([255, 255, 0, 0, 0, 0]);
  const d = decode(prof, entry, readChannels(entry, prof, { 2: buf }).vals);
  assert.equal(d.dimmer, 1);
  assert.deepEqual(d.rgb, [1, 0, 0]);
});

test('strobe flashes at the set rate', () => {
  const prof = lib.get('flood-rgbw-6ch-draft');
  let on = 0;
  for (let i = 0; i < 1000; i++) on += shutterState(prof, 255, i / 1000);
  assert.ok(on > 50 && on < 300, `on samples ${on}`);
});

test('colour power rule: one colour a third, white full, wheel beams full', () => {
  const flood = lib.get('flood-rgbw-6ch-draft');
  assert.ok(Math.abs(powerEstimate(flood, { intensity: 1, rgbRaw: [1, 0, 0], dimmerRaw: 1 }) - 440 / 3) < 1e-9);
  assert.equal(powerEstimate(flood, { intensity: 1, rgbRaw: [1, 1, 1], whiteOn: true, dimmerRaw: 1 }), 440);
  assert.equal(powerEstimate(lib.get('beam300-14ch-draft'), { intensity: 0.5 }), 300);
  assert.equal(powerEstimate(lib.get('beam300-14ch-draft'), { intensity: 0 }), 0);
});

test('profiles are validated', () => {
  assert.throws(() => sanitiseProfile({ id: 'x', name: 'x', channels: [{ type: 'nonsense' }] }));
  const p = sanitiseProfile({ id: 'x', name: 'X', channels: [{ type: 'dimmer' }], category: 'beam' });
  assert.equal(p.category, 'beam');
});

test('projector targets follow the cue spans', () => {
  const { stages } = normaliseStages(stagesJson);
  const s = stages.find((x) => x.key === 'n01_corridor');
  const t = defaultProjectorTargets(s);
  assert.equal(t.length, 3);
  assert.deepEqual(t[1].span, [0.0, 0.45]);
});
