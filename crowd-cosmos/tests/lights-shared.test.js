const test = require('node:test');
const assert = require('node:assert');
const FX = require('../public/shared/lightfx.js');
const { ClockSync } = require('../public/shared/clocksync.js');
const Mapper = require('../public/shared/mapper.js');
const Beacon = require('../public/shared/beacon.js');

const node = (x, y, h) => ({ x, y, h: h == null ? 0.3 : h });
const lum = (c) => (c[0] + c[1] + c[2]) / 3;

test('wave travels left to right', () => {
  const cue = { fx: 'wave', t0: 0, color: '#ffffff', dir: 'lr', period: 2, width: 0.15 };
  // Early in the period the left is lit and the right is dark; later the reverse.
  assert.ok(lum(FX.colorAt(cue, node(0.1, 0.5), 300)) > 150);
  assert.ok(lum(FX.colorAt(cue, node(0.9, 0.5), 300)) < 20);
  assert.ok(lum(FX.colorAt(cue, node(0.9, 0.5), 1650)) > 150);
});

test('ring reaches the back of the room after the front', () => {
  const cue = { fx: 'ring', t0: 0, color: '#ffffff', speed: 0.5, spacing: 2, width: 0.08 };
  assert.ok(lum(FX.colorAt(cue, node(0.5, 0.2), 400)) > 150);
  assert.ok(lum(FX.colorAt(cue, node(0.5, 0.8), 400)) < 20);
  assert.ok(lum(FX.colorAt(cue, node(0.5, 0.8), 1600)) > 150);
});

test('strobe is capped at 3 flashes a second, and calm phones only glow', () => {
  const cue = { fx: 'strobe', t0: 0, color: '#ffffff', hz: 20 };
  let flashes = 0, prev = 0;
  for (let t = 0; t < 1000; t += 5) { const l = lum(FX.colorAt(cue, node(0.5, 0.5), t)); if (l > 128 && prev <= 128) flashes++; prev = l; }
  assert.ok(flashes <= 3, `flashes ${flashes}`);
  const calm = Object.assign(node(0.5, 0.5), { calm: true });
  let jumps = 0; prev = lum(FX.colorAt(cue, calm, 0));
  for (let t = 5; t < 2000; t += 5) { const l = lum(FX.colorAt(cue, calm, t)); if (Math.abs(l - prev) > 40) jumps++; prev = l; }
  assert.strictEqual(jumps, 0);
  assert.strictEqual(FX.torchAt(Object.assign({ torch: true }, cue), calm, 0), false);
});

test('flash guard holds a phone back from a fourth flash in one second', () => {
  const g = new FX.FlashGuard();
  let lit = 0;
  for (let i = 0; i < 10; i++) { // 10 flashes in one second
    const on = g.filter([255, 255, 255], i * 100);
    if (lum(on) > 200) lit++;
    g.filter([0, 0, 0], i * 100 + 50);
  }
  assert.ok(lit <= 3, `lit ${lit}`);
});

test('text scrolls readable letters across the crowd', () => {
  const cols = FX.textColumns('HI');
  assert.strictEqual(cols.length, 12);
  // H's first column is a full vertical bar.
  assert.strictEqual(cols[0], 0b1111111);
  // In letters mode, the first letter H fills the room: left edge lit top to bottom, centre lit only in the middle row.
  const cue = { fx: 'text', t0: 0, text: 'HI', style: 'letters', color: '#ffffff', y0: 0, y1: 1 };
  assert.ok(lum(FX.colorAt(cue, node(0.05, 0.05), 100)) > 200);
  assert.ok(lum(FX.colorAt(cue, node(0.5, 0.05), 100)) < 10);
  assert.ok(lum(FX.colorAt(cue, node(0.5, 0.5), 100)) > 200);
  assert.strictEqual(FX.cleanText('hi <3 ~'), 'HI ♥ ');
});

test('image maps pixels onto the room', () => {
  const px = Buffer.from([255, 0, 0, 0, 0, 255]).toString('base64'); // 2×1: red | blue
  const cue = { fx: 'image', t0: 0, w: 2, h: 1, px };
  assert.deepStrictEqual(FX.colorAt(cue, node(0.2, 0.5), 0), [255, 0, 0]);
  assert.deepStrictEqual(FX.colorAt(cue, node(0.8, 0.5), 0), [0, 0, 255]);
});

test('crossfade and dim', () => {
  const a = { fx: 'solid', t0: 0, color: '#000000' }, b = { fx: 'solid', t0: 1000, color: '#ffffff', fade: 1000, dim: 0.5 };
  const mid = FX.blendedColor(a, b, node(0.5, 0.5), 1500);
  assert.ok(Math.abs(mid[0] - 64) <= 1);
});

test('speaker swarm: phones across the room take turns', () => {
  const cue = { fx: 'swarm', t0: 0, pattern: 'arp', bpm: 120 };
  const onAt = (x) => { for (let t = 0; t < 2000; t += 10) { const n = FX.swarmNote(cue, node(x, 0.5), t); if (n.on) return t; } return -1; };
  assert.ok(onAt(0.05) < onAt(0.5) && onAt(0.5) < onAt(0.95));
  assert.ok(FX.swarmNote(cue, node(0.95, 0.5), 0).midi > FX.swarmNote(cue, node(0.05, 0.5), 0).midi);
});

test('clock sync trusts the fastest round trips', () => {
  const c = new ClockSync();
  const trueOffset = 5000;
  const pings = [[10, 10], [200, 15], [12, 8], [400, 380], [9, 11], [11, 9]]; // [up, down] delays
  let t = 0;
  for (const [up, down] of pings) { const c0 = t; const s = c0 + up + trueOffset; const c1 = c0 + up + down; c.add(c0, s, c1); t += 1000; }
  assert.ok(Math.abs(c.offset - trueOffset) <= 3, `offset ${c.offset}`);
  assert.ok(c.locked);
});

test('camera mapping finds phones in a noisy picture', () => {
  const W = 320, H = 180, N = 400;
  const p = Mapper.plan(N, 200);
  let seed = 3; const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
  const phones = [];
  const used = new Set();
  while (phones.length < N) {
    const x = Math.floor(rnd() * (W - 4)) + 2, y = Math.floor(rnd() * (H - 4)) + 2;
    const k = `${x >> 2},${y >> 2}`; if (used.has(k)) continue; used.add(k);
    phones.push({ idx: phones.length + 1, x, y, b: 80 + rnd() * 150 });
  }
  const frames = [];
  for (let f = 0; f < p.frames; f++) {
    const exposure = 1 + (rnd() - 0.5) * 0.3; // the camera's exposure drifts between frames
    const L = new Float32Array(W * H);
    for (let i = 0; i < L.length; i++) L[i] = 20 + rnd() * 12; // dark room with sensor noise
    for (const ph of phones) if (Mapper.frameOn(ph.idx, f, p)) {
      L[ph.y * W + ph.x] += ph.b * exposure;
      for (const [dx, dy] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) L[(ph.y + dy) * W + ph.x + dx] += ph.b * 0.25 * exposure; // lens blur
    }
    frames.push(L);
  }
  const found = Mapper.decode(frames, W, H, p, { maxIdx: N });
  const byIdx = new Map(found.map((f) => [f.idx, f]));
  let right = 0, wrong = 0;
  for (const ph of phones) {
    const f = byIdx.get(ph.idx);
    if (!f) continue;
    if (Math.abs(f.x * W - ph.x - 0.5) <= 1.5 && Math.abs(f.y * H - ph.y - 0.5) <= 1.5) right++; else wrong++;
  }
  assert.ok(right >= N * 0.95, `found ${right}/${N}`);
  assert.ok(wrong <= N * 0.01, `misplaced ${wrong}`);
  const room = Mapper.toRoom(found);
  assert.ok(room.every((r) => r.x >= 0 && r.x <= 1 && r.y >= 0 && r.y <= 1));
});

test('PA timecode survives loud music and gives the start time to a few ms', () => {
  const sr = 48000, secs = 6;
  const audio = new Float32Array(sr * secs);
  let seed = 9; const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647) - 0.5;
  for (let i = 0; i < audio.length; i++) {
    const t = i / sr; // loud bass and mids, plus hiss and a cymbal-ish burst every half second
    audio[i] = 0.5 * Math.sin(2 * Math.PI * 55 * t) + 0.25 * Math.sin(2 * Math.PI * 440 * t) + 0.04 * rnd() + (t % 0.5 < 0.05 ? 0.15 * rnd() : 0);
  }
  const starts = [];
  for (let s = 1; s < secs; s++) {
    const pkt = Beacon.encodePacket(1000 + s, sr, { amp: 0.05 }); // packet 20 dB under the music
    const at = s * sr + 137;
    starts.push({ second: 1000 + s, ms: at * 1000 / sr });
    for (let i = 0; i < pkt.length; i++) audio[at + i] += pkt[i];
  }
  const dec = new Beacon.Decoder(sr);
  const heard = [];
  for (let i = 0; i < audio.length; i += 1024) {
    const chunk = audio.subarray(i, Math.min(audio.length, i + 1024));
    for (const h of dec.push(chunk, (i + chunk.length - 1) * 1000 / sr)) heard.push(h);
  }
  assert.strictEqual(heard.length, starts.length, JSON.stringify(heard));
  heard.forEach((h, i) => {
    assert.strictEqual(h.second, starts[i].second);
    assert.ok(Math.abs(h.at - starts[i].ms) < 4, `off by ${(h.at - starts[i].ms).toFixed(2)} ms`);
  });
});
