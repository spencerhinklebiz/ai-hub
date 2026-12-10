// Light effects for phones in the crowd. Every phone runs the same maths on a shared clock, so a
// "wave" is just each phone working out, from its own spot in the room, how lit it should be right now.
// Room coordinates: x 0..1 from the audience's left to right, y 0..1 from the stage to the back.
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else root.LightFX = factory();
})(typeof self !== 'undefined' ? self : this, function () {
  const MAX_FLASH_HZ = 3; // photosensitive-epilepsy guideline: no more than 3 flashes a second

  // ---------- 5×7 font (rows top to bottom, 5 bits, left bit first) ----------
  const FONT = {
    A: [14, 17, 17, 31, 17, 17, 17], B: [30, 17, 17, 30, 17, 17, 30], C: [14, 17, 16, 16, 16, 17, 14], D: [30, 17, 17, 17, 17, 17, 30],
    E: [31, 16, 16, 30, 16, 16, 31], F: [31, 16, 16, 30, 16, 16, 16], G: [14, 17, 16, 23, 17, 17, 15], H: [17, 17, 17, 31, 17, 17, 17],
    I: [14, 4, 4, 4, 4, 4, 14], J: [7, 2, 2, 2, 2, 18, 12], K: [17, 18, 20, 24, 20, 18, 17], L: [16, 16, 16, 16, 16, 16, 31],
    M: [17, 27, 21, 21, 17, 17, 17], N: [17, 17, 25, 21, 19, 17, 17], O: [14, 17, 17, 17, 17, 17, 14], P: [30, 17, 17, 30, 16, 16, 16],
    Q: [14, 17, 17, 17, 21, 18, 13], R: [30, 17, 17, 30, 20, 18, 17], S: [15, 16, 16, 14, 1, 1, 30], T: [31, 4, 4, 4, 4, 4, 4],
    U: [17, 17, 17, 17, 17, 17, 14], V: [17, 17, 17, 17, 17, 10, 4], W: [17, 17, 17, 21, 21, 21, 10], X: [17, 17, 10, 4, 10, 17, 17],
    Y: [17, 17, 17, 10, 4, 4, 4], Z: [31, 1, 2, 4, 8, 16, 31],
    0: [14, 17, 19, 21, 25, 17, 14], 1: [4, 12, 4, 4, 4, 4, 14], 2: [14, 17, 1, 2, 4, 8, 31], 3: [31, 2, 4, 2, 1, 17, 14],
    4: [2, 6, 10, 18, 31, 2, 2], 5: [31, 16, 30, 1, 1, 17, 14], 6: [6, 8, 16, 30, 17, 17, 14], 7: [31, 1, 2, 4, 8, 8, 8],
    8: [14, 17, 17, 14, 17, 17, 14], 9: [14, 17, 17, 15, 1, 2, 12],
    ' ': [0, 0, 0, 0, 0, 0, 0], '!': [4, 4, 4, 4, 4, 0, 4], '?': [14, 17, 1, 2, 4, 0, 4], '.': [0, 0, 0, 0, 0, 12, 12],
    ',': [0, 0, 0, 0, 12, 4, 8], "'": [12, 4, 8, 0, 0, 0, 0], '-': [0, 0, 0, 31, 0, 0, 0], ':': [0, 12, 12, 0, 12, 12, 0],
    '♥': [0, 10, 31, 31, 14, 4, 0], '#': [10, 10, 31, 10, 31, 10, 10], '&': [12, 18, 20, 8, 21, 18, 13], '+': [0, 4, 4, 31, 4, 4, 0],
    '/': [0, 1, 2, 4, 8, 16, 0], '*': [0, 21, 14, 31, 14, 21, 0],
  };
  function glyph(ch) {
    if (ch === '❤' || ch === '<3') return FONT['♥'];
    const g = FONT[ch] || FONT[String(ch).toUpperCase()];
    return g || null;
  }
  // Text as font columns: an array of 7-bit columns (bit 0 = top row), one blank column between letters.
  function textColumns(text) {
    const cols = [];
    const s = String(text || '').replace(/<3/g, '♥');
    for (const ch of s) {
      const g = glyph(ch);
      if (!g) continue;
      for (let c = 0; c < 5; c++) {
        let col = 0;
        for (let r = 0; r < 7; r++) if (g[r] & (16 >> c)) col |= 1 << r;
        cols.push(col);
      }
      cols.push(0);
    }
    return cols;
  }
  function cleanText(text) { return [...String(text || '').replace(/<3/g, '♥')].filter((ch) => glyph(ch)).join('').toUpperCase(); }

  // ---------- colours ----------
  const cache = new Map();
  function rgb(c) {
    if (Array.isArray(c)) return c;
    if (typeof c !== 'string') return [255, 255, 255];
    if (cache.has(c)) return cache.get(c);
    let out = [255, 255, 255];
    const m = /^#?([0-9a-f]{6})$/i.exec(c.trim());
    if (m) { const n = parseInt(m[1], 16); out = [(n >> 16) & 255, (n >> 8) & 255, n & 255]; }
    cache.set(c, out);
    return out;
  }
  function hsv(h, s, v) {
    h = ((h % 1) + 1) % 1;
    const i = Math.floor(h * 6), f = h * 6 - i, p = v * (1 - s), q = v * (1 - f * s), t = v * (1 - (1 - f) * s);
    const [r, g, b] = [[v, t, p], [q, v, p], [p, v, t], [p, q, v], [t, p, v], [v, p, q]][i % 6];
    return [Math.round(r * 255), Math.round(g * 255), Math.round(b * 255)];
  }
  const mix = (a, b, k) => [a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k, a[2] + (b[2] - a[2]) * k];
  const scale = (a, k) => [a[0] * k, a[1] * k, a[2] * k];
  const frac = (v) => v - Math.floor(v);
  const clamp01 = (v) => Math.max(0, Math.min(1, v));
  const bump = (d) => (d >= 1 ? 0 : 0.5 + 0.5 * Math.cos(Math.PI * d)); // smooth hump, 1 at 0, 0 at |d|>=1
  function hash01(n) { let x = Math.imul((n | 0) ^ 0x9e3779b9, 0x85ebca6b); x ^= x >>> 13; x = Math.imul(x, 0xc2b2ae35); x ^= x >>> 16; return (x >>> 0) / 4294967296; }
  function hashString(s) { let h = 2166136261; for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); } return (h >>> 0) / 4294967296; }

  // ---------- base64 image ----------
  function decodeImage(cue) {
    if (cue._img) return cue._img;
    const s = cue.px || '';
    let bytes;
    if (typeof atob === 'function') { const bin = atob(s); bytes = new Uint8Array(bin.length); for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i); }
    else bytes = new Uint8Array(Buffer.from(s, 'base64'));
    Object.defineProperty(cue, '_img', { value: bytes, enumerable: false });
    return bytes;
  }

  // ---------- speaker swarm ----------
  const SCALES = { minorPent: [0, 3, 5, 7, 10], majorPent: [0, 2, 4, 7, 9], dorian: [0, 2, 3, 5, 7, 9, 10], lydian: [0, 2, 4, 6, 7, 9, 11] };
  // Which note this phone plays right now. Same answer on every phone and on the screen preview.
  function swarmNote(cue, node, t) {
    const el = (t - cue.t0) / 1000;
    if (el < 0) return null;
    const bpm = cue.bpm || 100, beat = el * bpm / 60;
    const scale = SCALES[cue.scale] || SCALES.minorPent;
    const root = 48 + ((cue.root != null ? cue.root : 2) % 12);
    const pattern = cue.pattern || 'arp';
    // Left of the room plays low, right plays high.
    const degree = Math.floor(node.x * scale.length * 2);
    const midi = root + scale[degree % scale.length] + 12 * Math.floor(degree / scale.length) + (pattern === 'bells' ? 24 : 12);
    if (pattern === 'pad') {
      const bar = Math.floor(beat / 4);
      const chordDeg = [0, 3, 4, 2][bar % 4]; // i, iv, v, iii-ish steps through the scale
      const d = (Math.floor(node.h * 3) * 2 + chordDeg) % scale.length;
      return { midi: root + 12 + scale[d] + (node.y > 0.5 ? 0 : 12), on: true, vel: 0.5, start: cue.t0 + bar * 4 * 60000 / bpm, dur: 4 * 60 / bpm, beat };
    }
    if (pattern === 'shaker') {
      const step = Math.floor(beat * 4);
      const mine = Math.floor(node.h * 4);
      const on = step % 4 === mine || (step % 8 === 6 && node.h > 0.5);
      return { midi: 0, noise: true, on, vel: on ? 0.6 : 0, start: cue.t0 + step * 15000 / bpm, dur: 0.06, beat };
    }
    // arp / bells: a note travels across the room from left to right every bar.
    const sub = pattern === 'bells' ? 2 : 4;
    const step = Math.floor(beat * sub);
    const slots = sub * 4;
    const mySlot = Math.floor(node.x * slots);
    const sweepOk = !cue.sweep || Math.abs(frac(beat / 8) - node.y) < 0.25;
    const on = step % slots === mySlot && sweepOk;
    return { midi, on, vel: on ? 0.7 : 0, start: cue.t0 + step * 60000 / bpm / sub, dur: pattern === 'bells' ? 1.2 : 0.25, beat };
  }

  // ---------- the effects ----------
  // cue: { fx, t0 (server ms), colour params..., dim 0..1 }
  // node: { x, y, h (0..1 per-phone random), calm, vote, px: [r,g,b] for live pixels, pair }
  // returns [r, g, b] (0..255)
  function colorAt(cue, node, t) {
    if (!cue) return [0, 0, 0];
    const el = Math.max(0, (t - (cue.t0 || 0)) / 1000);
    const c1 = rgb(cue.color || '#ffffff'), c2 = rgb(cue.color2 || '#000000');
    let out;
    switch (cue.fx) {
      case 'black': out = [0, 0, 0]; break;
      case 'solid': out = c1; break;
      case 'pulse': {
        const bpm = cue.bpm || 120, ph = frac(el * bpm / 60);
        out = mix(c2, c1, 0.12 + 0.88 * Math.exp(-ph * 5));
        break;
      }
      case 'wave': {
        const dir = cue.dir || 'lr';
        const a = dir === 'lr' ? node.x : dir === 'rl' ? 1 - node.x : dir === 'fb' ? node.y : 1 - node.y;
        const w = cue.width || 0.18, period = cue.period || 2;
        const c = frac(el / period) * (1 + 2 * w) - w;
        out = mix(c2, c1, bump(Math.abs(a - c) / w));
        break;
      }
      case 'ring': {
        const ox = cue.ox != null ? cue.ox : 0.5, oy = cue.oy != null ? cue.oy : 0;
        const d = Math.hypot(node.x - ox, node.y - oy);
        const speed = cue.speed || 0.5, spacing = cue.spacing || 0.45, w = cue.width || 0.1;
        const ph = el * speed - d;
        if (ph < 0) { out = c2; break; }
        const k = frac(ph / spacing) * spacing;
        out = mix(c2, c1, Math.max(bump(k / w), bump((spacing - k) / w)));
        break;
      }
      case 'chase': {
        const n = cue.bands || 6, bpm = cue.bpm || 120;
        const step = Math.floor(el * bpm / 60);
        const band = Math.min(n - 1, Math.floor(node.x * n));
        const colors = (cue.colors && cue.colors.length ? cue.colors : [cue.color || '#ffffff']).map(rgb);
        const col = colors[Math.floor(step / n) % colors.length];
        const phase = frac(el * bpm / 60);
        out = band === step % n ? scale(col, 0.25 + 0.75 * Math.exp(-phase * 2)) : c2;
        break;
      }
      case 'rainbow': out = hsv(node.x * 0.8 + node.y * 0.35 - el * (cue.speed || 0.15), 0.9, 1); break;
      case 'sparkle': {
        const rate = cue.rate || 4, slot = Math.floor(el * rate);
        const seed = Math.floor(node.h * 1e6) + slot * 7919;
        const lit = hash01(seed) < (cue.density || 0.12);
        out = lit ? scale(c1, Math.exp(-frac(el * rate) * 4)) : c2;
        break;
      }
      case 'strobe': {
        const hz = Math.min(MAX_FLASH_HZ, Math.max(0.5, cue.hz || 3));
        if (node.calm) { out = mix(c2, c1, 0.5 + 0.5 * Math.sin(el * Math.PI)); break; }
        out = frac(el * hz) < 0.3 ? c1 : c2;
        break;
      }
      case 'lighter': {
        const f = 0.82 + 0.18 * Math.sin(el * 9 + node.h * 40) * Math.sin(el * 3.3 + node.h * 13);
        out = scale(rgb(cue.color || '#ff9a3c'), f);
        break;
      }
      case 'text': {
        const cols = cue._cols || Object.defineProperty(cue, '_cols', { value: textColumns(cue.text), enumerable: false })._cols;
        if (!cols.length) { out = c2; break; }
        const y0 = cue.y0 != null ? cue.y0 : 0.12, y1 = cue.y1 != null ? cue.y1 : 0.88;
        const row = Math.floor(((node.y - y0) / (y1 - y0)) * 7);
        if (row < 0 || row > 6) { out = c2; break; }
        let col;
        if (cue.style === 'letters') {
          // One big letter at a time fills the room.
          const per = cue.letterMs || 700;
          const nLetters = Math.ceil(cols.length / 6);
          const li = Math.floor(el * 1000 / per) % (nLetters + 1);
          if (li >= nLetters) { out = c2; break; }
          col = li * 6 + Math.min(4, Math.floor(node.x * 5));
        } else {
          const view = cue.view || 16, speed = cue.speed || 6; // font columns visible, columns per second
          const total = cols.length + view;
          const off = frac((el * speed) / total) * total - view;
          col = Math.floor(node.x * view + off);
        }
        out = col >= 0 && col < cols.length && (cols[col] >> row) & 1 ? c1 : c2;
        break;
      }
      case 'image': {
        const w = cue.w | 0, h = cue.h | 0;
        if (!w || !h || !cue.px) { out = c2; break; }
        const img = decodeImage(cue);
        const ix = Math.min(w - 1, Math.floor(node.x * w)), iy = Math.min(h - 1, Math.floor(node.y * h));
        const i = (iy * w + ix) * 3;
        out = [img[i] || 0, img[i + 1] || 0, img[i + 2] || 0];
        break;
      }
      case 'vote': {
        const colors = (cue.colors || []).map(rgb);
        out = node.vote != null && colors[node.vote] ? colors[node.vote] : scale(c1, 0.25 + 0.15 * Math.sin(el * 2 + node.h * 9));
        break;
      }
      case 'pixel': out = node.px || [0, 0, 0]; break;
      case 'swarm': {
        const n = swarmNote(cue, node, t);
        if (!n) { out = [0, 0, 0]; break; }
        const hue = n.noise ? 0.12 : frac((n.midi % 12) / 12 + 0.55);
        const since = (t - n.start) / 1000;
        const lvl = n.on ? Math.exp(-Math.max(0, since) * (n.noise ? 12 : 3)) : 0;
        out = scale(hsv(hue, 0.75, 1), 0.08 + 0.92 * lvl);
        break;
      }
      case 'golden': out = scale(rgb('#ffcc33'), 0.75 + 0.25 * Math.sin(el * 6)); break;
      default: out = [0, 0, 0];
    }
    const dim = cue.dim == null ? 1 : clamp01(cue.dim);
    return [Math.round(out[0] * dim), Math.round(out[1] * dim), Math.round(out[2] * dim)];
  }

  // Crossfade from the previous cue over cue.fade ms.
  function blendedColor(prev, cue, node, t) {
    const now = colorAt(cue, node, t);
    if (!prev || !cue || !cue.fade) return now;
    const k = clamp01((t - cue.t0) / cue.fade);
    if (k >= 1) return now;
    const before = colorAt(prev, node, t);
    return mix(before, now, k).map(Math.round);
  }

  // Should the flashlight be on? Only during strobes and pulses, and never for calm phones.
  function torchAt(cue, node, t) {
    if (!cue || node.calm || !cue.torch) return false;
    const el = (t - cue.t0) / 1000;
    if (cue.fx === 'strobe') return frac(el * Math.min(MAX_FLASH_HZ, cue.hz || 3)) < 0.3;
    if (cue.fx === 'pulse') return frac(el * (cue.bpm || 120) / 60) < 0.12 && (cue.bpm || 120) / 60 <= MAX_FLASH_HZ;
    return false;
  }

  // Safety net on each phone: whatever the desk sends, a phone never flashes more than 3 times a second.
  class FlashGuard {
    constructor(maxPerSec) { this.max = maxPerSec || MAX_FLASH_HZ; this.flashes = []; this.lastL = 0; this.held = null; }
    filter(color, tMs) {
      const L = (0.2126 * color[0] + 0.7152 * color[1] + 0.0722 * color[2]) / 255;
      while (this.flashes.length && tMs - this.flashes[0] > 1000) this.flashes.shift();
      const rising = L - this.lastL > 0.4;
      if (rising) {
        if (this.flashes.length >= this.max) { this.held = this.held || color.map((v) => v * 0.35); return this.held; }
        this.flashes.push(tMs);
      }
      this.held = null;
      this.lastL = L;
      return color;
    }
  }

  const FX = ['black', 'solid', 'pulse', 'wave', 'ring', 'chase', 'rainbow', 'sparkle', 'strobe', 'lighter', 'text', 'image', 'vote', 'pixel', 'swarm', 'golden'];

  return { FX, MAX_FLASH_HZ, colorAt, blendedColor, torchAt, swarmNote, FlashGuard, textColumns, cleanText, rgb, hsv, hash01, hashString, SCALES };
});
