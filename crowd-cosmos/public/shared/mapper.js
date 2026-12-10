// Camera mapping: find where every phone is in the room.
// Each phone gets a number. For a few seconds every phone blinks its number in binary while a
// camera on stage watches. Each bit is shown twice (as is, then inverted), so the camera compares a
// pixel against itself and lighting changes cancel out. A short checksum rejects noise.
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else root.Mapper = factory();
})(typeof self !== 'undefined' ? self : this, function () {
  const CHECK_BITS = 6;

  function plan(count, frameMs) {
    const idBits = Math.max(4, Math.ceil(Math.log2(count + 2)));
    const bits = idBits + CHECK_BITS;
    return { idBits, bits, frames: 2 + 2 * bits, frameMs: frameMs || 200 };
  }
  function checksum(idx) {
    let x = Math.imul(idx ^ 0x5bd1e995, 0x27d4eb2d);
    x ^= x >>> 15;
    return (x >>> 0) % (1 << CHECK_BITS);
  }
  function bitsFor(idx, p) {
    const out = [];
    for (let b = p.idBits - 1; b >= 0; b--) out.push((idx >> b) & 1);
    const c = checksum(idx);
    for (let b = CHECK_BITS - 1; b >= 0; b--) out.push((c >> b) & 1);
    return out;
  }
  // Is phone `idx` lit in frame `f`? Frame 0 is all on, frame 1 all off, then each bit and its inverse.
  function frameOn(idx, f, p) {
    if (f === 0) return true;
    if (f === 1) return false;
    const k = Math.floor((f - 2) / 2);
    if (k >= p.bits) return false;
    const bit = bitsFor(idx, p)[k];
    return (f - 2) % 2 === 0 ? bit === 1 : bit === 0;
  }

  // frames: one luminance array per frame (0..255), all w*h. Returns [{ idx, x, y, pixels }] with x, y in 0..1 image space.
  function decode(frames, w, h, p, opts) {
    opts = Object.assign({ minContrast: 30, bitRatio: 0.3, maxIdx: Infinity }, opts || {});
    if (frames.length < p.frames) throw new Error(`need ${p.frames} frames, got ${frames.length}`);
    const found = new Map();
    const on = frames[0], off = frames[1];
    for (let i = 0; i < w * h; i++) {
      const contrast = on[i] - off[i];
      if (contrast < opts.minContrast) continue;
      let idx = 0, check = 0, ok = true;
      for (let k = 0; k < p.bits; k++) {
        const d = frames[2 + 2 * k][i] - frames[3 + 2 * k][i];
        if (Math.abs(d) < contrast * opts.bitRatio) { ok = false; break; }
        const bit = d > 0 ? 1 : 0;
        if (k < p.idBits) idx = (idx << 1) | bit; else check = (check << 1) | bit;
      }
      if (!ok || idx < 1 || idx > opts.maxIdx || check !== checksum(idx)) continue;
      let f = found.get(idx);
      if (!f) { f = { xs: [], ys: [], wsum: 0 }; found.set(idx, f); }
      f.xs.push(i % w); f.ys.push(Math.floor(i / w)); f.wsum += contrast;
    }
    const med = (a) => { const s = a.slice().sort((x, y) => x - y); return s[Math.floor(s.length / 2)]; };
    const out = [];
    for (const [idx, f] of found) out.push({ idx, x: (med(f.xs) + 0.5) / w, y: (med(f.ys) + 0.5) / h, pixels: f.xs.length });
    return out.sort((a, b) => a.idx - b.idx);
  }

  // Camera on stage looks at the audience: the image's left is the audience's right, and the top of
  // the image is the back of the room. Stretch the found phones to fill the room map.
  function toRoom(points, opts) {
    opts = Object.assign({ mirror: true, margin: 0.04 }, opts || {});
    if (!points.length) return [];
    let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
    for (const p of points) { x0 = Math.min(x0, p.x); x1 = Math.max(x1, p.x); y0 = Math.min(y0, p.y); y1 = Math.max(y1, p.y); }
    const sx = Math.max(1e-6, x1 - x0), sy = Math.max(1e-6, y1 - y0), m = opts.margin;
    return points.map((p) => {
      let x = (p.x - x0) / sx, y = (p.y - y0) / sy;
      if (opts.mirror) x = 1 - x;
      y = 1 - y; // top of the image = back of the room
      return { idx: p.idx, x: m + x * (1 - 2 * m), y: m + y * (1 - 2 * m) };
    });
  }

  return { plan, frameOn, bitsFor, checksum, decode, toRoom, CHECK_BITS };
});
