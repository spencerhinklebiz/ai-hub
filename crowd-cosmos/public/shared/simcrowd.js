// A believable fake crowd for demos, tests and rehearsal without phones.
// step(now) returns [[id, message], ...] in the same format real phones send.
(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.SimCrowd = api;
})(typeof self !== 'undefined' ? self : this, function () {
  function rng(seed) {
    let s = seed >>> 0 || 1;
    return () => { s = (s * 1664525 + 1013904223) >>> 0; return s / 4294967296; };
  }

  class SimCrowd {
    constructor(n, opts) {
      this.opts = Object.assign({ seed: 42, dropEveryMs: 32000, hum: true, hearts: true, birthdays: true, root: 2 }, opts || {});
      this.rand = rng(this.opts.seed);
      this.people = [];
      for (let i = 0; i < n; i++) this.people.push(this._person(i));
      this.lastStep = 0;
      this.lastCluster = 0;
    }

    _person(i) {
      const r = this.rand;
      // People cluster near the stage (top) and the bar (right).
      const zone = r();
      const pos = zone < 0.55 ? { x: 0.3 + r() * 0.4, y: 0.12 + r() * 0.3 }
        : zone < 0.8 ? { x: 0.75 + r() * 0.2, y: 0.4 + r() * 0.45 }
          : { x: 0.05 + r() * 0.6, y: 0.45 + r() * 0.45 };
      const semis = [0, 3, 5, 7, 10, 12, 15];
      return {
        id: 'sim' + String(i).padStart(4, '0') + Math.floor(r() * 1e4),
        pos, phase: r() * Math.PI * 2, vigor: 0.4 + r() * 0.6, tapRate: 0.05 + r() * 0.3,
        restBpm: 58 + r() * 30, humNote: 146.83 * Math.pow(2, semis[Math.floor(r() * semis.length)] / 12) * (r() < 0.5 ? 1 : 0.5),
        detune: (r() - 0.5) * 0.06, humming: false, nextHumChange: 0,
        birthday: { month: 1 + Math.floor(r() * 12), day: 1 + Math.floor(r() * 28) },
        introduced: false,
      };
    }

    // 0..1 "how hard is the music hitting": slow build to a drop, then release.
    intensity(now) {
      const p = (now % this.opts.dropEveryMs) / this.opts.dropEveryMs;
      if (p < 0.7) return 0.2 + 0.5 * (p / 0.7);
      if (p < 0.85) return 1;
      return 1 - (p - 0.85) / 0.15 * 0.75;
    }

    step(now) {
      const out = [];
      const dt = this.lastStep ? (now - this.lastStep) / 1000 : 0.1;
      this.lastStep = now;
      const I = this.intensity(now);
      const r = this.rand;
      const t = now / 1000;
      // Every so often a group taps together (that is what makes constellations).
      const cluster = now - this.lastCluster > 3500 && r() < dt * 0.6;
      let clusterMembers = new Set();
      if (cluster) {
        this.lastCluster = now;
        // A seed person and their nearest neighbours count in and tap together.
        const k = 3 + Math.floor(r() * 4);
        const seed = this.people[Math.floor(r() * this.people.length)];
        this.people.map((q, i) => ({ i, d: Math.hypot(q.pos.x - seed.pos.x, q.pos.y - seed.pos.y) }))
          .sort((a, b) => a.d - b.d).slice(0, k).forEach((e) => clusterMembers.add(e.i));
      }
      this.people.forEach((p, idx) => {
        if (!p.introduced) {
          p.introduced = true;
          out.push([p.id, { type: 'pos', x: p.pos.x, y: p.pos.y }]);
          if (this.opts.birthdays) out.push([p.id, { type: 'birthday', month: p.birthday.month, day: p.birthday.day }]);
        }
        const sway = Math.sin(t * (1.2 + I) + p.phase);
        out.push([p.id, { type: 'motion', x: 0.6 * sway * p.vigor + 0.3 * Math.sin(t * 0.13), y: 0.4 * Math.cos(t * 0.9 + p.phase) * p.vigor, shake: Math.max(0, Math.min(1, I * p.vigor * (0.6 + 0.4 * r()))) }]);
        if (r() < dt * p.tapRate * (0.3 + 1.2 * I) || clusterMembers.has(idx)) out.push([p.id, { type: 'tap' }]);
        if (this.opts.hum) {
          if (now > p.nextHumChange) { p.humming = r() < 0.45; p.nextHumChange = now + 2000 + r() * 5000; }
          if (p.humming) out.push([p.id, { type: 'pitch', hz: p.humNote * (1 + p.detune + 0.01 * Math.sin(t * 5 + p.phase)), confidence: 0.85, level: 0.4 + 0.5 * r() }]);
          else if (r() < 0.05) out.push([p.id, { type: 'pitch', hz: 0 }]);
        }
        if (this.opts.hearts && r() < dt * 0.5) out.push([p.id, { type: 'bpm', bpm: p.restBpm + 45 * I * p.vigor + (r() - 0.5) * 4, confidence: 0.7 }]);
      });
      return out;
    }
  }

  return { SimCrowd };
});
