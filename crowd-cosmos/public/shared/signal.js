// Signal helpers shared by phone pages and tests: hum pitch, fingertip heart rate, music scales.
(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.Signal = api;
})(typeof self !== 'undefined' ? self : this, function () {
  // ---------- Pitch (YIN-style difference function) ----------
  // buf: Float32Array of mono samples. Returns { hz, confidence } or { hz: 0, confidence: 0 }.
  function detectPitch(buf, sampleRate, opts) {
    const minHz = (opts && opts.minHz) || 70;
    const maxHz = (opts && opts.maxHz) || 1000;
    const threshold = (opts && opts.threshold) || 0.15;
    const n = buf.length;
    let rms = 0;
    for (let i = 0; i < n; i++) rms += buf[i] * buf[i];
    rms = Math.sqrt(rms / n);
    if (rms < ((opts && opts.minRms) || 0.01)) return { hz: 0, confidence: 0, rms };
    const maxLag = Math.min(Math.floor(sampleRate / minHz), Math.floor(n / 2));
    const minLag = Math.max(2, Math.floor(sampleRate / maxHz));
    const W = n - maxLag;
    const d = new Float32Array(maxLag + 1);
    for (let lag = 1; lag <= maxLag; lag++) {
      let s = 0;
      for (let i = 0; i < W; i++) {
        const diff = buf[i] - buf[i + lag];
        s += diff * diff;
      }
      d[lag] = s;
    }
    // Cumulative mean normalised difference.
    const cmnd = new Float32Array(maxLag + 1);
    cmnd[0] = 1;
    let running = 0;
    for (let lag = 1; lag <= maxLag; lag++) {
      running += d[lag];
      cmnd[lag] = running > 0 ? d[lag] * lag / running : 1;
    }
    let best = -1;
    for (let lag = minLag; lag <= maxLag; lag++) {
      if (cmnd[lag] < threshold) {
        while (lag + 1 <= maxLag && cmnd[lag + 1] < cmnd[lag]) lag++;
        best = lag;
        break;
      }
    }
    if (best < 0) {
      // Fall back to the global minimum if it is reasonably low.
      let m = Infinity;
      for (let lag = minLag; lag <= maxLag; lag++) if (cmnd[lag] < m) { m = cmnd[lag]; best = lag; }
      if (m > 0.4) return { hz: 0, confidence: 0, rms };
    }
    // Parabolic interpolation around the minimum.
    let lagF = best;
    if (best > 1 && best < maxLag) {
      const a = cmnd[best - 1], b = cmnd[best], c = cmnd[best + 1];
      const denom = a - 2 * b + c;
      if (denom !== 0) lagF = best + 0.5 * (a - c) / denom;
    }
    return { hz: sampleRate / lagF, confidence: Math.max(0, Math.min(1, 1 - cmnd[best])), rms };
  }

  // ---------- Heart rate from fingertip-over-camera brightness ----------
  // samples: [{t: ms, v: brightness}], ~5-15 seconds at 15-60 fps.
  // Returns { bpm, confidence } using autocorrelation of the detrended, smoothed signal.
  function estimateBpm(samples, opts) {
    const minBpm = (opts && opts.minBpm) || 40;
    const maxBpm = (opts && opts.maxBpm) || 200;
    if (!samples || samples.length < 30) return { bpm: 0, confidence: 0 };
    // Resample to a uniform 30 Hz grid.
    const fs = 30;
    const t0 = samples[0].t, t1 = samples[samples.length - 1].t;
    const dur = (t1 - t0) / 1000;
    if (dur < 4) return { bpm: 0, confidence: 0 };
    const n = Math.floor(dur * fs);
    const x = new Float64Array(n);
    let j = 0;
    for (let i = 0; i < n; i++) {
      const t = t0 + i * 1000 / fs;
      while (j < samples.length - 2 && samples[j + 1].t < t) j++;
      const a = samples[j], b = samples[j + 1];
      const f = b.t === a.t ? 0 : (t - a.t) / (b.t - a.t);
      x[i] = a.v + (b.v - a.v) * Math.max(0, Math.min(1, f));
    }
    // Detrend with a 1-second moving average, then smooth with a short one.
    const detr = movingAverage(x, fs);
    const y = new Float64Array(n);
    for (let i = 0; i < n; i++) y[i] = x[i] - detr[i];
    const z = movingAverage(y, 3);
    let mean = 0;
    for (let i = 0; i < n; i++) mean += z[i];
    mean /= n;
    let energy = 0;
    for (let i = 0; i < n; i++) { z[i] -= mean; energy += z[i] * z[i]; }
    if (energy <= 0) return { bpm: 0, confidence: 0 };
    const minLag = Math.floor(fs * 60 / maxBpm);
    const maxLag = Math.min(n - 1, Math.ceil(fs * 60 / minBpm));
    const r = new Float64Array(maxLag + 1);
    for (let lag = minLag; lag <= maxLag; lag++) {
      let s = 0;
      for (let i = 0; i + lag < n; i++) s += z[i] * z[i + lag];
      r[lag] = s / energy;
    }
    // First strong local maximum (avoids locking onto 2x the period).
    let best = -1, bestVal = -Infinity;
    let globalMax = -Infinity;
    for (let lag = minLag + 1; lag < maxLag; lag++) globalMax = Math.max(globalMax, r[lag]);
    for (let lag = minLag + 1; lag < maxLag; lag++) {
      if (r[lag] > r[lag - 1] && r[lag] >= r[lag + 1] && r[lag] > 0.8 * globalMax) { best = lag; bestVal = r[lag]; break; }
    }
    if (best < 0) return { bpm: 0, confidence: 0 };
    let lagF = best;
    const a = r[best - 1], b = r[best], c = r[best + 1];
    const denom = a - 2 * b + c;
    if (denom !== 0) lagF = best + 0.5 * (a - c) / denom;
    return { bpm: 60 * fs / lagF, confidence: Math.max(0, Math.min(1, bestVal)) };
  }

  function movingAverage(x, w) {
    const n = x.length;
    const out = new Float64Array(n);
    const half = Math.floor(w / 2);
    let s = 0, count = 0, lo = 0, hi = -1;
    for (let i = 0; i < n; i++) {
      const L = Math.max(0, i - half), H = Math.min(n - 1, i + half);
      while (hi < H) { hi++; s += x[hi]; count++; }
      while (lo < L) { s -= x[lo]; lo++; count--; }
      out[i] = s / count;
    }
    return out;
  }

  // ---------- Music ----------
  const NOTE_NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
  const SCALES = {
    minorPent: [0, 3, 5, 7, 10],
    majorPent: [0, 2, 4, 7, 9],
    dorian: [0, 2, 3, 5, 7, 9, 10],
    lydian: [0, 2, 4, 6, 7, 9, 11],
    minor: [0, 2, 3, 5, 7, 8, 10],
  };
  const hzToMidi = (hz) => 69 + 12 * Math.log2(hz / 440);
  const midiToHz = (m) => 440 * Math.pow(2, (m - 69) / 12);

  // Snap a frequency to the nearest note of a scale (root = pitch class 0-11).
  function snapToScale(hz, root, scaleName) {
    const scale = SCALES[scaleName] || SCALES.minorPent;
    const m = hzToMidi(hz);
    let best = null, bestDist = Infinity;
    const base = Math.floor(m) - 12;
    for (let k = base; k <= base + 24; k++) {
      const pc = ((k - root) % 12 + 12) % 12;
      if (!scale.includes(pc)) continue;
      const dist = Math.abs(k - m);
      if (dist < bestDist) { bestDist = dist; best = k; }
    }
    return { midi: best, hz: midiToHz(best), pc: ((best % 12) + 12) % 12, name: NOTE_NAMES[((best % 12) + 12) % 12], cents: (m - best) * 100 };
  }

  // Weighted pitch-class histogram -> up to `max` chord tones, strongest first.
  function chordFromPitchClasses(weights, max) {
    const ranked = weights.map((w, pc) => ({ pc, w })).filter((e) => e.w > 0).sort((a, b) => b.w - a.w);
    const tones = ranked.slice(0, max || 4).map((e) => e.pc);
    return { tones, name: nameChord(tones) };
  }

  const CHORD_SHAPES = [
    { q: '', iv: [0, 4, 7] }, { q: 'm', iv: [0, 3, 7] }, { q: 'sus2', iv: [0, 2, 7] }, { q: 'sus4', iv: [0, 5, 7] },
    { q: '7', iv: [0, 4, 7, 10] }, { q: 'm7', iv: [0, 3, 7, 10] }, { q: 'maj7', iv: [0, 4, 7, 11] }, { q: '5', iv: [0, 7] },
    { q: 'm7(no5)', iv: [0, 3, 10] }, { q: 'add9', iv: [0, 2, 4, 7] }, { q: 'm(add11)', iv: [0, 3, 5, 7] },
  ];
  function nameChord(tones) {
    if (!tones.length) return '';
    if (tones.length === 1) return NOTE_NAMES[tones[0]];
    const set = new Set(tones);
    let best = null;
    for (const root of tones) {
      for (const shape of CHORD_SHAPES) {
        const pcs = shape.iv.map((i) => (root + i) % 12);
        const hit = pcs.filter((p) => set.has(p)).length;
        const miss = tones.length - hit;
        const score = hit * 2 - miss - (pcs.length - hit) * 1.5 + (root === tones[0] ? 0.5 : 0);
        if (!best || score > best.score) best = { score, name: NOTE_NAMES[root] + shape.q };
      }
    }
    return best.name;
  }

  return { detectPitch, estimateBpm, movingAverage, snapToScale, chordFromPitchClasses, nameChord, hzToMidi, midiToHz, NOTE_NAMES, SCALES };
});
