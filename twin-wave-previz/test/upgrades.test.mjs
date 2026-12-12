import test from 'node:test';
import assert from 'node:assert';
import fs from 'node:fs';
import * as THREE from 'three';
import { zipSync, unzipSync } from 'three/addons/libs/fflate.module.js';
import { FixtureLibrary, decode } from '../renderer/js/patch.js';
import { panTiltFor, LOOKS } from '../renderer/js/looks.js';
import { compactUSDZ } from '../renderer/js/arExport.js';

const lib = new FixtureLibrary(JSON.parse(fs.readFileSync(new URL('../data/fixture-library.json', import.meta.url))));
const dirFromPanTilt = (panDeg, tiltDeg) => {
  const p = THREE.MathUtils.degToRad(panDeg), t = THREE.MathUtils.degToRad(tiltDeg);
  return new THREE.Vector3(Math.sin(t) * Math.sin(p), Math.cos(t), Math.sin(t) * Math.cos(p));
};

test('built-in looks aim moving heads where they mean to, through the patch inverts and offsets', () => {
  const profile = lib.get(lib.defaultFor('300Beam'));
  assert.ok(profile.channels.some((c) => c.type === 'pan'), 'the default beam profile has pan');
  const pi = profile.channels.findIndex((c) => c.type === 'pan'), pfi = profile.channels.findIndex((c) => c.type === 'panFine');
  const ti = profile.channels.findIndex((c) => c.type === 'tilt'), tfi = profile.channels.findIndex((c) => c.type === 'tiltFine');
  const entries = [{}, { panInvert: true }, { tiltInvert: true, panOffset: 30 }, { panInvert: true, tiltInvert: true, tiltOffset: -10 }];
  let worst = 0;
  for (const e of entries) {
    for (let k = 0; k < 40; k++) {
      const el = (k * 7) % 80 + 5, az = (k * 53) % 360 - 180;
      const dir = new THREE.Vector3(Math.cos(THREE.MathUtils.degToRad(el)) * Math.sin(THREE.MathUtils.degToRad(az)), Math.sin(THREE.MathUtils.degToRad(el)), Math.cos(THREE.MathUtils.degToRad(el)) * Math.cos(THREE.MathUtils.degToRad(az)));
      const pt = panTiltFor(profile, e, dir);
      assert.ok(pt, `reachable ${el} ${az}`);
      const vals = new Array(profile.channels.length).fill(0);
      vals[pi] = pt.pan >> 8; if (pfi >= 0) vals[pfi] = pt.pan & 255;
      vals[ti] = pt.tilt >> 8; if (tfi >= 0) vals[tfi] = pt.tilt & 255;
      const d = decode(profile, e, vals);
      worst = Math.max(worst, dirFromPanTilt(d.pan, d.tilt).angleTo(dir));
    }
  }
  assert.ok(THREE.MathUtils.radToDeg(worst) < 0.5, `aim error ${THREE.MathUtils.radToDeg(worst).toFixed(3)}°`);
  assert.ok(LOOKS.length >= 5 && LOOKS.every((l) => l.id && l.label && l.note && typeof l.fx === 'function'));
});

test('AR files: geometry text is trimmed and every file starts on a 64-byte boundary', () => {
  const enc = new TextEncoder();
  const layer = '#usda 1.0\n\t\tpoint3f[] points = [(1.234567, -0.000001, 2.500000), (10.00000, 3.141593, -7.25)]\n' +
    '\t\tnormal3f[] normals = [(0.000000, -1.000000, 0.000000)]\n\t\ttexCoord2f[] primvars:st = [(0.1234567, 1)]\n' +
    '\t\tint[] faceVertexIndices = [0, 1, 2]\n\tfloat inputs:roughness = 0.9000000\n';
  const files = { 'model.usda': enc.encode(layer), 'geometries/G.usda': enc.encode(layer), 'textures/T.png': new Uint8Array(1234).fill(7) };
  const out = compactUSDZ(zipSync(files, { level: 0 }));
  const back = unzipSync(out);
  const text = new TextDecoder().decode(back['geometries/G.usda']);
  assert.match(text, /points = \[\(1\.2346,0,2\.5\),\(10,3\.1416,-7\.25\)\]/);
  assert.match(text, /normals = \[\(0,-1,0\)\]/);
  assert.match(text, /st = \[\(0\.12346,1\)\]/);
  assert.match(text, /faceVertexIndices = \[0,1,2\]/);
  assert.match(text, /roughness = 0\.9000000/, 'other lines are left alone');
  assert.deepEqual(Array.from(back['textures/T.png']), Array.from(files['textures/T.png']));
  // walk the local headers: data must start at a multiple of 64 and be stored, not compressed
  const dv = new DataView(out.buffer, out.byteOffset, out.byteLength);
  let p = 0, n = 0;
  while (dv.getUint32(p, true) === 0x04034b50) {
    const method = dv.getUint16(p + 8, true), size = dv.getUint32(p + 18, true);
    const nameLen = dv.getUint16(p + 26, true), extraLen = dv.getUint16(p + 28, true);
    const data = p + 30 + nameLen + extraLen;
    assert.equal(method, 0); assert.equal(data % 64, 0, `file ${n} at ${data}`);
    p = data + size; n++;
  }
  assert.equal(n, 3);
});
