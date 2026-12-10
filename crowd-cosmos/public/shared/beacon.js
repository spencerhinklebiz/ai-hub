// Timecode carried by the PA, for when the venue network gives up.
// Once a second the beacon plays a short, very high packet (about 17.5–19 kHz, quiet): a steady
// "start" tone, then the show's second count in 20 bits (16 bits of seconds + a 4-bit check), one
// frequency for 0 and another for 1. A phone that hears it knows the show time, and because it is
// timed by when the sound reaches that phone, the back of the room is automatically delayed to match.
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else root.Beacon = factory();
})(typeof self !== 'undefined' ? self : this, function () {
  const DEFAULTS = { fPre: 18250, f0: 17500, f1: 19000, preMs: 40, bitMs: 16, rampMs: 4, amp: 0.2, bits: 16 };
  const CHECK = 4;

  function check4(s) { return ((s ^ (s >> 4) ^ (s >> 8) ^ (s >> 12)) & 15) ^ 10; }
  function packetMs(o) { o = Object.assign({}, DEFAULTS, o); return o.preMs + (o.bits + CHECK) * o.bitMs; }

  function encodePacket(second, sr, o) {
    o = Object.assign({}, DEFAULTS, o);
    const s = second & ((1 << o.bits) - 1);
    const bits = [];
    for (let b = o.bits - 1; b >= 0; b--) bits.push((s >> b) & 1);
    const c = check4(s);
    for (let b = CHECK - 1; b >= 0; b--) bits.push((c >> b) & 1);
    const preN = Math.round(sr * o.preMs / 1000), bitN = Math.round(sr * o.bitMs / 1000);
    const n = preN + bitN * bits.length, ramp = Math.round(sr * o.rampMs / 1000);
    const out = new Float32Array(n);
    let phase = 0;
    for (let i = 0; i < n; i++) {
      const f = i < preN ? o.fPre : bits[Math.floor((i - preN) / bitN)] ? o.f1 : o.f0;
      phase += 2 * Math.PI * f / sr; // continuous phase: no clicks between bits
      let env = 1;
      if (i < ramp) env = 0.5 - 0.5 * Math.cos(Math.PI * i / ramp);
      else if (i > n - ramp) env = 0.5 - 0.5 * Math.cos(Math.PI * (n - i) / ramp);
      out[i] = o.amp * env * Math.sin(phase);
    }
    return out;
  }

  function goertzel(buf, start, len, f, sr) {
    const w = 2 * Math.PI * f / sr, k = 2 * Math.cos(w);
    let s1 = 0, s2 = 0;
    const N = buf.length;
    for (let i = 0; i < len; i++) {
      const x = buf[(start + i) % N];
      const s0 = x + k * s1 - s2;
      s2 = s1; s1 = s0;
    }
    return s1 * s1 + s2 * s2 - k * s1 * s2;
  }

  // Feed it microphone audio in chunks; it returns packets it heard, each with the local time (ms) the packet started.
  class Decoder {
    constructor(sr, o) {
      this.sr = sr;
      this.o = Object.assign({}, DEFAULTS, { ratio: 6, floor: 1e-7 }, o);
      this.size = Math.ceil(sr * 1.2);
      this.buf = new Float32Array(this.size);
      this.n = 0; // samples seen
      this.hop = Math.max(1, Math.round(sr * 0.002));
      this.win = Math.round(sr * 0.008);
      this.nextHop = this.win;
      this.run = 0; this.firstCross = -1; this.pending = null; this.quietUntil = 0;
      this.preN = Math.round(sr * this.o.preMs / 1000);
      this.bitN = Math.round(sr * this.o.bitMs / 1000);
      this.total = this.preN + this.bitN * (this.o.bits + CHECK);
    }
    // samples: Float32Array; endMs: local time of the last sample.
    push(samples, endMs) {
      const found = [];
      const lastAbs = this.n + samples.length - 1; // index of the chunk's last sample
      for (let i = 0; i < samples.length; i++) {
        this.buf[this.n % this.size] = samples[i];
        this.n++;
        if (this.n >= this.nextHop) { this.nextHop += this.hop; this._step(); }
        if (this.pending != null && this.n >= this.pending + this.total + 4) {
          const r = this._read(this.pending);
          if (r != null) found.push({ second: r, at: endMs - (lastAbs - this.pending) * 1000 / this.sr });
          this.quietUntil = this.pending + this.total + Math.round(this.sr * 0.1);
          this.pending = null;
        }
      }
      return found;
    }
    _step() {
      if (this.pending != null || this.n < this.quietUntil) return;
      const start = this.n - this.win, o = this.o, sr = this.sr;
      const pre = goertzel(this.buf, start, this.win, o.fPre, sr);
      const side = (goertzel(this.buf, start, this.win, o.fPre - 1200, sr) + goertzel(this.buf, start, this.win, o.fPre + 1500, sr)) / 2;
      const norm = pre / (this.win * this.win);
      const hit = norm > o.floor && pre > side * o.ratio;
      if (hit) {
        if (this.run === 0) this.firstCross = this.n;
        this.run++;
        // A preamble is steady for its whole length; bits of data alternate and won't hold that long.
        if (this.run * this.hop >= this.preN * 0.5) {
          this.pending = this.firstCross - Math.round(this.win / 2);
          this.run = 0;
        }
      } else this.run = 0;
    }
    _read(s0) {
      const o = this.o, sr = this.sr, nb = o.bits + CHECK;
      let v = 0;
      const bits = [];
      for (let k = 0; k < nb; k++) {
        const a = s0 + this.preN + k * this.bitN + Math.round(this.bitN * 0.15);
        const len = Math.round(this.bitN * 0.7);
        const p0 = goertzel(this.buf, a, len, o.f0, sr), p1 = goertzel(this.buf, a, len, o.f1, sr);
        bits.push(p1 > p0 ? 1 : 0);
      }
      for (let k = 0; k < o.bits; k++) v = (v << 1) | bits[k];
      let c = 0;
      for (let k = o.bits; k < nb; k++) c = (c << 1) | bits[k];
      return c === check4(v) ? v : null;
    }
  }

  return { DEFAULTS, encodePacket, packetMs, Decoder, goertzel, check4 };
});
