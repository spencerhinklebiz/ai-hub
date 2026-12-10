// Crowd aggregation: turns many phones' raw inputs into one show state.
// Pure logic with an injected clock so it can be tested without sockets.
// Runs on the server (Node) and in the browser (window.CrowdLib) for demo mode.
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory(require('./signal.js'), require('./astro.js'));
  else root.CrowdLib = factory(root.Signal, root.Astro);
})(typeof self !== 'undefined' ? self : this, function (Signal, Astro) {

const SYLLABLES = ['ar', 'vel', 'on', 'is', 'ka', 'ly', 'ra', 'mis', 'tor', 'ae', 'zen', 'qu', 'el', 'nyx', 'or', 'sa', 'thi', 'um', 'lo', 'dra'];
const SUFFIX = ['the Lantern', 'the Swimmer', 'the Open Hand', 'the Gate', 'the Drum', 'the Twin Fires', 'the Long Wave', 'the Crown', 'the Dancer', 'the Bell', 'the River', 'the Kite'];

function hash(str) {
  let h = 2166136261;
  for (let i = 0; i < str.length; i++) { h ^= str.charCodeAt(i); h = Math.imul(h, 16777619); }
  return h >>> 0;
}

function constellationName(ids) {
  const h = hash(ids.slice().sort().join('|'));
  const a = SYLLABLES[h % SYLLABLES.length];
  const b = SYLLABLES[(h >>> 5) % SYLLABLES.length];
  const c = SYLLABLES[(h >>> 10) % SYLLABLES.length];
  const word = (a + b + (ids.length > 3 ? c : '')).replace(/^./, (m) => m.toUpperCase());
  return `${word}, ${SUFFIX[(h >>> 15) % SUFFIX.length]}`;
}

// Deterministic "where in the room" for phones that never chose a spot.
function defaultPosition(id) {
  const h = hash(id);
  return { x: 0.08 + ((h & 0xffff) / 0xffff) * 0.84, y: 0.15 + (((h >>> 16) & 0xffff) / 0xffff) * 0.7 };
}

class Crowd {
  constructor(opts) {
    this.opts = Object.assign({
      root: 2, scale: 'minorPent', // D minor pentatonic: wrong notes are hard to sing
      syncWindowMs: 300, syncRadius: 0.22, minStars: 3, maxConstellations: 5, constellationLifeMs: 25000, idleMs: 15000,
      signHoldMs: 4000,
    }, opts || {});
    this.clients = new Map();
    this.constellations = [];
    this.tapLog = []; // { id, t }
    this.ripples = [];
    this.energy = 0;
    this.signCycle = { active: false, index: 0, startedAt: 0 };
    this.lastTick = 0;
  }

  join(id, now) {
    if (!this.clients.has(id)) {
      this.clients.set(id, {
        id, joinedAt: now, lastSeen: now, pos: defaultPosition(id), posChosen: false,
        tilt: { x: 0, y: 0 }, shake: 0, taps: [], pitch: null, bpm: null, sign: null, activity: 0,
      });
    }
    return this.clients.get(id);
  }

  leave(id) { this.clients.delete(id); }

  input(id, msg, now) {
    const c = this.join(id, now);
    c.lastSeen = now;
    switch (msg.type) {
      case 'motion': {
        const bx = clamp(Number(msg.x) || 0, -1, 1), by = clamp(Number(msg.y) || 0, -1, 1);
        c.tilt = { x: bx, y: by };
        c.shake = clamp(Number(msg.shake) || 0, 0, 1);
        break;
      }
      case 'tap': {
        c.taps.push(now);
        c.taps = c.taps.filter((t) => now - t < 3000);
        this.tapLog.push({ id, t: now });
        const x = msg.x != null ? clamp(+msg.x, 0, 1) : c.pos.x;
        const y = msg.y != null ? clamp(+msg.y, 0, 1) : c.pos.y;
        this.ripples.push({ x: c.pos.x, y: c.pos.y, px: x, py: y, t: now, id });
        this._detectSync(now);
        break;
      }
      case 'pos':
        c.pos = { x: clamp(+msg.x, 0, 1), y: clamp(+msg.y, 0, 1) };
        c.posChosen = true;
        break;
      case 'pitch':
        if (msg.hz > 60 && msg.hz < 1200 && (msg.confidence ?? 1) > 0.5) {
          const snap = Signal.snapToScale(+msg.hz, this.opts.root, this.opts.scale);
          c.pitch = { hz: +msg.hz, snapHz: snap.hz, pc: snap.pc, name: snap.name, at: now, level: clamp(+msg.level || 0.5, 0, 1) };
        } else if (msg.hz === 0) {
          c.pitch = null;
        }
        break;
      case 'bpm':
        if (msg.bpm >= 40 && msg.bpm <= 200 && (msg.confidence ?? 1) > 0.3) c.bpm = { bpm: +msg.bpm, at: now };
        break;
      case 'birthday': {
        const m = Math.round(+msg.month), d = Math.round(+msg.day);
        if (m >= 1 && m <= 12 && d >= 1 && d <= 31) c.sign = Astro.sunSignFor(m, d);
        break;
      }
      case 'sign':
        if (msg.sign >= 0 && msg.sign < 12) c.sign = Math.floor(msg.sign);
        break;
      default:
        break;
    }
  }

  // A constellation needs `minStars` phones that are close together in the room and tap inside
  // the same short window. Requiring nearness keeps a big crowd's random taps from colliding.
  _detectSync(now) {
    const { syncWindowMs: w, syncRadius: rad, minStars, maxConstellations } = this.opts;
    this.tapLog = this.tapLog.filter((e) => now - e.t < 2000);
    const latest = this.tapLog[this.tapLog.length - 1];
    if (!latest || !this.clients.has(latest.id)) return null;
    const me = this.clients.get(latest.id);
    const near = (a, b) => Math.hypot(a.x - b.x, a.y - b.y) <= rad;

    // A constellation still forming (a tap inside the window, under 3s old) absorbs nearby tappers.
    for (const k of this.constellations) {
      if (now - k.lastTap > w || now - k.born > 1500) continue;
      const members = k.ids.filter((id) => this.clients.has(id)).map((id) => this.clients.get(id).pos);
      if (k.ids.includes(latest.id)) { k.lastTap = now; return k; }
      if (members.some((p) => near(p, me.pos))) {
        k.ids.push(latest.id);
        k.lastTap = now;
        k.edges = minimumSpanningTree(k.ids.map((id) => this.clients.get(id).pos));
        return k;
      }
    }
    const recentIds = [...new Set(this.tapLog.filter((e) => now - e.t <= w).map((e) => e.id))]
      .filter((id) => this.clients.has(id) && near(this.clients.get(id).pos, me.pos))
      .filter((id) => !this.constellations.some((k) => now - k.born < 3000 && k.ids.includes(id)));
    if (recentIds.length < minStars) return null;
    const stars = recentIds.map((id) => this.clients.get(id).pos);
    const c = { ids: recentIds, name: constellationName(recentIds), born: now, lastTap: now, edges: minimumSpanningTree(stars) };
    this.constellations.push(c);
    while (this.constellations.length > maxConstellations) this.constellations.shift();
    return c;
  }

  startSignCycle(now) { this.signCycle = { active: true, index: 0, startedAt: now }; }
  stopSignCycle() { this.signCycle.active = false; }

  // Returns the aggregate snapshot sent to screens (and recorded for replay).
  tick(now) {
    const dt = this.lastTick ? Math.min(1, (now - this.lastTick) / 1000) : 0.05;
    this.lastTick = now;
    for (const [id, c] of this.clients) if (now - c.lastSeen > this.opts.idleMs) this.clients.delete(id);
    this.constellations = this.constellations.filter((k) => now - k.born < this.opts.constellationLifeMs);
    this.ripples = this.ripples.filter((r) => now - r.t < 2500);

    const list = [...this.clients.values()];
    let tx = 0, ty = 0, act = 0;
    const pcWeights = new Array(12).fill(0);
    const voices = [];
    const hearts = [];
    const signCounts = new Array(12).fill(0);
    for (const c of list) {
      tx += c.tilt.x; ty += c.tilt.y;
      const tapRate = c.taps.filter((t) => now - t < 3000).length / 3; // taps/sec
      c.activity = clamp(c.shake * 0.7 + Math.min(1, tapRate / 3) * 0.6, 0, 1);
      act += c.activity;
      if (c.pitch && now - c.pitch.at < 1500) {
        pcWeights[c.pitch.pc] += c.pitch.level;
        voices.push({ id: c.id, hz: c.pitch.snapHz, raw: c.pitch.hz, name: c.pitch.name, level: c.pitch.level, x: c.pos.x, y: c.pos.y });
      }
      if (c.bpm && now - c.bpm.at < 10000) hearts.push({ id: c.id, bpm: c.bpm.bpm, x: c.pos.x, y: c.pos.y });
      if (c.sign != null) signCounts[c.sign]++;
    }
    const n = list.length;
    const target = n ? act / n : 0;
    // Rise fast, fall slow, so a burst of crowd energy lingers.
    const k = target > this.energy ? 1 - Math.exp(-dt * 4) : 1 - Math.exp(-dt * 0.6);
    this.energy += (target - this.energy) * k;

    const bpms = hearts.map((h) => h.bpm).sort((a, b) => a - b);
    const crowdBpm = bpms.length ? (bpms.length % 2 ? bpms[(bpms.length - 1) / 2] : (bpms[bpms.length / 2 - 1] + bpms[bpms.length / 2]) / 2) : 0;

    let currentSign = null;
    if (this.signCycle.active) {
      const present = signCounts.map((cnt, i) => (cnt > 0 ? i : -1)).filter((i) => i >= 0);
      const order = present.length ? present : [...Array(12).keys()];
      const step = Math.floor((now - this.signCycle.startedAt) / this.opts.signHoldMs);
      currentSign = order[step % order.length];
    }

    return {
      t: now,
      count: n,
      energy: round(this.energy),
      tilt: { x: round(n ? tx / n : 0), y: round(n ? ty / n : 0) },
      stars: list.map((c) => ({ id: c.id, x: round(c.pos.x), y: round(c.pos.y), a: round(c.activity), sign: c.sign })),
      ripples: this.ripples.map((r) => ({ x: round(r.x), y: round(r.y), age: now - r.t })),
      constellations: this.constellations.map((k) => ({ name: k.name, ids: k.ids, edges: k.edges, age: now - k.born })),
      voices,
      chord: Signal.chordFromPitchClasses(pcWeights, 4),
      hearts,
      bpm: round(crowdBpm, 1),
      signs: signCounts,
      currentSign,
    };
  }
}

// Prim's algorithm over the stars; returns index pairs.
function minimumSpanningTree(points) {
  const n = points.length;
  if (n < 2) return [];
  const inTree = new Array(n).fill(false);
  const best = new Array(n).fill(Infinity);
  const parent = new Array(n).fill(-1);
  best[0] = 0;
  const edges = [];
  for (let it = 0; it < n; it++) {
    let u = -1;
    for (let i = 0; i < n; i++) if (!inTree[i] && (u < 0 || best[i] < best[u])) u = i;
    inTree[u] = true;
    if (parent[u] >= 0) edges.push([parent[u], u]);
    for (let v = 0; v < n; v++) {
      if (inTree[v]) continue;
      const d = Math.hypot(points[u].x - points[v].x, points[u].y - points[v].y);
      if (d < best[v]) { best[v] = d; parent[v] = u; }
    }
  }
  return edges;
}

function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }
function round(v, p) { const f = Math.pow(10, p == null ? 3 : p); return Math.round(v * f) / f; }

return { Crowd, constellationName, minimumSpanningTree, defaultPosition };
});
