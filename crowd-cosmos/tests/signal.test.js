const test = require('node:test');
const assert = require('node:assert');
const S = require('../public/shared/signal.js');

function tone(hz, sr, n, harmonics) {
  const buf = new Float32Array(n);
  for (let i = 0; i < n; i++) {
    let v = 0;
    (harmonics || [1]).forEach((amp, k) => { v += amp * Math.sin(2 * Math.PI * hz * (k + 1) * i / sr); });
    buf[i] = 0.3 * v;
  }
  return buf;
}

test('detects a pure hum', () => {
  for (const hz of [110, 196, 261.63, 440]) {
    const r = S.detectPitch(tone(hz, 48000, 2048), 48000);
    assert.ok(Math.abs(r.hz - hz) / hz < 0.01, `${hz} -> ${r.hz}`);
    assert.ok(r.confidence > 0.8);
  }
});

test('detects a voice-like tone with strong overtones, not the octave', () => {
  const hz = 150;
  const r = S.detectPitch(tone(hz, 44100, 2048, [0.6, 1.0, 0.7, 0.4]), 44100);
  assert.ok(Math.abs(r.hz - hz) / hz < 0.02, `got ${r.hz}`);
});

test('silence and noise give no pitch', () => {
  assert.strictEqual(S.detectPitch(new Float32Array(2048), 48000).hz, 0);
  const noise = new Float32Array(2048);
  let seed = 1;
  for (let i = 0; i < noise.length; i++) { seed = (seed * 16807) % 2147483647; noise[i] = (seed / 2147483647 - 0.5) * 0.5; }
  assert.strictEqual(S.detectPitch(noise, 48000).hz, 0);
});

function pulse(bpm, seconds, fps, noise) {
  const out = [];
  let seed = 7;
  for (let i = 0; i < seconds * fps; i++) {
    const t = i * 1000 / fps;
    const phase = (t / 1000) * bpm / 60;
    // Sharp systolic peak + slow drift + noise, like a fingertip PPG.
    const beat = Math.exp(-Math.pow(((phase % 1) - 0.2) * 6, 2));
    seed = (seed * 16807) % 2147483647;
    out.push({ t: t + (i % 3) * 2, v: 120 + 3 * beat + 2 * Math.sin(t / 3000) + (noise || 0) * (seed / 2147483647 - 0.5) });
  }
  return out;
}

test('estimates heart rate from a fingertip signal', () => {
  for (const bpm of [55, 72, 95, 130]) {
    const r = S.estimateBpm(pulse(bpm, 10, 30, 0.8));
    assert.ok(Math.abs(r.bpm - bpm) < 3, `${bpm} -> ${r.bpm}`);
  }
});

test('too little data gives no heart rate', () => {
  assert.strictEqual(S.estimateBpm(pulse(70, 2, 30)).bpm, 0);
});

test('snaps to D minor pentatonic and names chords', () => {
  const D = 2;
  const s = S.snapToScale(445, D, 'minorPent'); // A4-ish -> A
  assert.strictEqual(s.name, 'A');
  assert.strictEqual(S.snapToScale(300, D, 'minorPent').name, 'D'); // between D4 and D#4 -> D
  assert.strictEqual(S.nameChord([2, 5, 9]), 'Dm');
  assert.strictEqual(S.nameChord([7, 11, 2]), 'G');
  const c = S.chordFromPitchClasses([0, 0, 5, 0, 0, 3, 0, 0, 0, 4, 0, 0], 3);
  assert.deepStrictEqual(c.tones, [2, 9, 5]);
  assert.strictEqual(c.name, 'Dm');
});
