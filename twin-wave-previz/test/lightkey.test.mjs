import test from 'node:test';
import assert from 'node:assert';
import fs from 'node:fs';
import { readLightkeyProject, readLightkeyTable, profileFromLightkey, guessFamily, matchToStage, profileIdFor } from '../renderer/js/lightkey.js';
import { sanitiseProfile, decode, shutterState, Patch, FixtureLibrary } from '../renderer/js/patch.js';
import { normaliseStages } from '../renderer/js/stageLoader.js';

const sample = fs.readFileSync(new URL('./fixtures/sample.lightkeyproj', import.meta.url));

test('reads fixtures, universes, 1-based addresses and modes from a Lightkey show', () => {
  const { fixtures, lxProfiles } = readLightkeyProject(sample);
  assert.strictEqual(lxProfiles.size, 3);
  assert.deepStrictEqual(fixtures.map((f) => [f.name, f.universe, f.address, f.channels, f.mode]), [
    ['FL1', 2, 10, 4, 'Mode 1'], ['FL2', 2, 14, 4, 'Mode 1'], ['4TB1', 2, 100, 3, 'Mode 1'], ['8TB1', 2, 103, 3, 'Mode 1'], ['MH1', 2, 200, 8, 'Mode 2'],
  ]);
});

test('turns Lightkey profiles into fixture types with the real channel order', () => {
  const { fixtures, lxProfiles } = readLightkeyProject(sample);
  const fl = profileFromLightkey(lxProfiles.get(fixtures[0].lxProfileUUID), 0, { family: 'flood', fallback: { watts: 440 } });
  assert.deepStrictEqual(fl.channels.map((c) => c.type), ['dimmer', 'green', 'blue', 'red']);
  assert.strictEqual(fl.id, profileIdFor('Acme', 'Flood', 'Mode 1'));
  assert.strictEqual(fl.watts, 440);
  assert.strictEqual(fl.verified, true);
  sanitiseProfile(fl);
  const tube = profileFromLightkey(lxProfiles.get(fixtures[2].lxProfileUUID), 0);
  assert.deepStrictEqual(tube.channels.map((c) => c.type), ['dimmer', 'hue', 'saturation']);
  const mh = profileFromLightkey(lxProfiles.get(fixtures[4].lxProfileUUID), 1);
  assert.deepStrictEqual(mh.channels.map((c) => c.type), ['pan', 'panFine', 'tilt', 'tiltFine', 'dimmer', 'shutter', 'ignore', 'zoom']);
  assert.strictEqual(mh.category, 'beam');
  assert.deepStrictEqual(mh.zoomRange, [4, 28]);
  assert.strictEqual(mh.panRange, 540);
  assert.deepStrictEqual(mh.shutter.map((r) => [r.from, r.to, r.mode]), [[0, 31, 'closed'], [32, 63, 'open'], [64, 255, 'strobe']]);
  assert.strictEqual(shutterState(sanitiseProfile(mh), 10, 0), 0);
  assert.strictEqual(shutterState(sanitiseProfile(mh), 40, 0), 1);
});

test('decodes the flood channel order and hue/saturation tubes', () => {
  const { fixtures, lxProfiles } = readLightkeyProject(sample);
  const fl = sanitiseProfile(profileFromLightkey(lxProfiles.get(fixtures[0].lxProfileUUID), 0));
  const d = decode(fl, {}, [255, 0, 0, 255]); // full, red only (channel 4)
  assert.deepStrictEqual(d.rgb, [1, 0, 0]);
  const tube = sanitiseProfile(profileFromLightkey(lxProfiles.get(fixtures[2].lxProfileUUID), 0));
  const t = decode(tube, {}, [255, 85, 255]); // hue 1/3 = green, full saturation
  assert.ok(t.rgb[1] > 0.99 && t.rgb[0] < 0.01 && t.rgb[2] < 0.01);
  const w = decode(tube, {}, [255, 0, 0]); // no saturation = white
  assert.deepStrictEqual(w.rgb.map((v) => Math.round(v)), [1, 1, 1]);
});

test('reads the TSV export, including counts and leading zeros', () => {
  const tsv = 'Universe\tAddress\tCount\tManufacturer\tModel\tMode\tChannels\tShort name\tComments\n'
    + '1\t001\t1\tAcme\tRechargeable PAR Light\tMode 1\t4\t3PK1\t\n'
    + '1\t073\t1\tAcme\tTube\tMode 1\t3\t4TB1\t\n'
    + '1\t145\t2\tAcme\tTube\tMode 1\t3\t8TB\t\n';
  const { fixtures } = readLightkeyTable(tsv);
  assert.deepStrictEqual(fixtures.map((f) => [f.name, f.address]), [['3PK1', 1], ['4TB1', 73], ['8TB 1', 145], ['8TB 2', 148]]);
  assert.throws(() => readLightkeyTable('a\tb\n1\t2'), /column/);
});

test('guesses what kind of fixture each Lightkey fixture is', () => {
  const g = (name, model) => guessFamily({ name, manufacturer: '', model });
  assert.strictEqual(g('3PK1', 'Rechargeable PAR Light'), 'uplight');
  assert.strictEqual(g('9PK1', 'Big 9'), 'bigUplight');
  assert.strictEqual(g('4TB3', 'Tube'), 'tube4');
  assert.strictEqual(g('8TB3', 'Tube'), 'tube8');
  assert.strictEqual(g('FL5', 'Flood'), 'flood');
  assert.strictEqual(g('MH2', 'SampleMove LED'), 'beam');
  assert.strictEqual(g('Key', 'LED PAR 64'), 'par');
});

const stages = normaliseStages(JSON.parse(fs.readFileSync(new URL('../data/previz_stages.json', import.meta.url), 'utf8'))).stages;
const lkRig = [
  ...Array.from({ length: 12 }, (_, i) => ({ name: `3PK${i + 1}`, family: 'uplight' })),
  ...Array.from({ length: 7 }, (_, i) => ({ name: `4TB${i + 1}`, family: 'tube4' })),
  ...Array.from({ length: 4 }, (_, i) => ({ name: `8TB${i + 1}`, family: 'tube8' })),
  ...Array.from({ length: 6 }, (_, i) => ({ name: `FL${i + 1}`, family: 'flood' })),
  ...Array.from({ length: 4 }, (_, i) => ({ name: `MH${i + 1}`, family: 'beam' })),
  { name: '9PK1', family: 'bigUplight' }, { name: '9PK2', family: 'bigUplight' },
];

test('pairs a stage with Lightkey fixtures by kind, in order', () => {
  const corridor = stages.find((s) => s.key === 'n01_corridor');
  const m = matchToStage(lkRig, corridor.fixtures);
  assert.strictEqual(m.assign.get('Beam A1'), 'MH1');
  assert.strictEqual(m.assign.get('Beam A4'), 'MH4');
  assert.ok(!m.assign.has('Beam B1')); // 8 beams on the stage, 4 movers in Lightkey
  assert.strictEqual(m.assign.get('Flood wash 1'), 'FL1');
  assert.strictEqual(m.assign.get('Uplight L1a'), '3PK1');
  assert.strictEqual(m.assign.get('Big uplight riser 2'), '9PK2');
  assert.ok(m.unmatched.includes('Par djkey 1')); // no pars in this Lightkey rig
  assert.deepStrictEqual(m.unusedLk, []);
  // each Lightkey fixture used once
  const names = [...m.assign.values()];
  assert.strictEqual(new Set(names).size, names.length);
});

test('air tubes take the 4-foot tubes left over, then the 8-foot ones; fixed and reserved pairings hold', () => {
  const portal = stages.find((s) => s.key === 'portal');
  const m = matchToStage(lkRig, portal.fixtures);
  const air = portal.fixtures.filter((f) => f.family === 'airTube').map((f) => m.assign.get(f.id));
  assert.deepStrictEqual(air.slice(0, 4), ['4TB4', '4TB5', '4TB6', '4TB7']);
  assert.deepStrictEqual(air.slice(4, 8), ['8TB1', '8TB2', '8TB3', '8TB4']);
  const fixed = new Map([['Flood wash 1', 'FL6']]);
  const m2 = matchToStage(lkRig, portal.fixtures, fixed, new Set(['FL1']));
  assert.strictEqual(m2.assign.get('Flood wash 1'), 'FL6');
  assert.ok(![...m2.assign.values()].includes('FL1'));
});

test('dark patch entries get no DMX, no conflicts and no universe', () => {
  const lib = new FixtureLibrary(JSON.parse(fs.readFileSync(new URL('../data/fixture-library.json', import.meta.url), 'utf8')));
  const p = new Patch();
  p.set('A', { profile: 'generic-rgb-3ch', universe: 1, address: 1 });
  p.set('B', { profile: 'generic-rgb-3ch', universe: 1, address: 1, off: true });
  assert.strictEqual(p.live('B'), null);
  assert.strictEqual(p.conflicts(['A', 'B'], lib).size, 0);
  assert.deepStrictEqual(p.universes(['B']), []);
});

// ---- LightkeyLink: the app-side pairing, with a minimal stand-in for the app
import { LightkeyLink } from '../renderer/js/lkLink.js';

function fakeApp() {
  const library = new FixtureLibrary(JSON.parse(fs.readFileSync(new URL('../data/fixture-library.json', import.meta.url), 'utf8')));
  return { settings: {}, library, patch: new Patch() };
}

test('pairing every stage gives each stage its own conflict-free pairings', () => {
  const app = fakeApp();
  const lk = new LightkeyLink(app);
  let addr = 1;
  app.settings.lightkey = { fixtures: lkRig.map((f) => ({ ...f, universe: 1, address: (addr += 8) - 8, profile: 'generic-rgb-3ch' })) };
  lk.applyToAll(stages, { keep: false });
  for (const s of stages) {
    app.patch.scope = s.key;
    const ids = s.fixtures.map((f) => f.id);
    assert.strictEqual(app.patch.conflicts(ids, app.library).size, 0, `${s.key} has overlapping addresses`);
    const names = ids.map((id) => app.patch.get(id)).filter((e) => e && !e.off).map((e) => e.lk);
    assert.strictEqual(new Set(names).size, names.length, `${s.key} uses a Lightkey fixture twice`);
  }
  // the same name means different spots on different stages, so each stage keeps its own
  app.patch.scope = 'portal';
  assert.strictEqual(app.patch.get('Air tube 1').lk, '4TB4');
  app.patch.scope = 'horizon';
  assert.strictEqual(app.patch.get('Air tube 1').lk, '8TB1');
});

test('importing a show adds its fixture types, and a new import moves linked fixtures to the new address', () => {
  const app = fakeApp();
  const lk = new LightkeyLink(app);
  const r = lk.importFile('sample.lightkeyproj', new Uint8Array(sample));
  assert.deepStrictEqual([r.count, r.types, r.draftTypes, r.fromProject], [5, 3, 0, true]);
  assert.ok(app.library.get('lk-acme-flood-mode-1').verified);
  assert.strictEqual(lk.fixture('MH1').family, 'beam');
  assert.strictEqual(lk.fixture('8TB1').family, 'tube8');
  lk.link('s1', 'Flood wash 1', 'FL2');
  lk.fixture('FL2').address = 300;
  assert.deepStrictEqual(lk.refreshLinks(), { followed: 1, gone: 0 });
  assert.strictEqual(app.patch.getFor('s1', 'Flood wash 1').address, 300);
  app.settings.lightkey.fixtures = app.settings.lightkey.fixtures.filter((f) => f.name !== 'FL2');
  assert.deepStrictEqual(lk.refreshLinks(), { followed: 0, gone: 1 });
  assert.strictEqual(app.patch.getFor('s1', 'Flood wash 1').off, true);
});

test('a TSV import without channel layouts makes draft types sized to Lightkey\'s channel count', () => {
  const app = fakeApp();
  const lk = new LightkeyLink(app);
  const tsv = 'Universe\tAddress\tCount\tManufacturer\tModel\tMode\tChannels\tShort name\n1\t241\t1\tCineG\tFlood\tMode 1\t4\tFL1\n';
  const r = lk.importFile('gear.tsv', new TextEncoder().encode(tsv));
  assert.strictEqual(r.draftTypes, 1);
  const p = app.library.get(lk.fixture('FL1').profile);
  assert.strictEqual(p.channels.length, 4);
  assert.strictEqual(p.verified, false);
});
