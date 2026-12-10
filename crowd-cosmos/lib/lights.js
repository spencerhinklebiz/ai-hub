// The light desk: turns the audience's phones into lights, and runs the moments that single phones out
// (golden ticket, duets), ask the room (votes), or say goodbye (keepsakes).
// It never stores who anyone is: phones are only known by a random id that lives on the phone.
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const FX = require('../public/shared/lightfx.js');
const Mapper = require('../public/shared/mapper.js');

const COLOR_RE = /^#[0-9a-f]{6}$/i;
const DUET_MARKS = ['◆', '●', '▲', '★', '✚', '☾', '♪', '✿', '■', '♥'];
const DUET_PATTERNS = ['10000000', '10100000', '11000000', '10010000']; // 8 steps at 4 a second: at most 2 flashes a second
const CODE_CHARS = 'ACDEFHJKMNPRTUVWXY34679';

function code(n) { let s = ''; for (let i = 0; i < n; i++) s += CODE_CHARS[crypto.randomInt(CODE_CHARS.length)]; return s; }
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const num = (v, d, a, b) => (Number.isFinite(+v) ? clamp(+v, a, b) : d);

// Only known fields, in known ranges, reach the phones.
function cleanCue(c) {
  if (!c || !FX.FX.includes(c.fx)) return null;
  const out = { fx: c.fx };
  for (const k of ['color', 'color2']) if (COLOR_RE.test(c[k] || '')) out[k] = c[k];
  if (Array.isArray(c.colors)) out.colors = c.colors.filter((x) => COLOR_RE.test(x)).slice(0, 8);
  if (['lr', 'rl', 'fb', 'bf'].includes(c.dir)) out.dir = c.dir;
  if (['scroll', 'letters'].includes(c.style)) out.style = c.style;
  if (['arp', 'pad', 'shaker', 'bells'].includes(c.pattern)) out.pattern = c.pattern;
  if (FX.SCALES[c.scale]) out.scale = c.scale;
  if (typeof c.text === 'string') out.text = FX.cleanText(c.text).slice(0, 80);
  const nums = { bpm: [20, 200], hz: [0.5, FX.MAX_FLASH_HZ], period: [0.3, 30], width: [0.02, 0.6], speed: [0.02, 30], spacing: [0.1, 3], bands: [2, 16], rate: [0.5, 12], density: [0.01, 1], dim: [0, 1], fade: [0, 10000], ox: [0, 1], oy: [0, 1], y0: [0, 1], y1: [0, 1], view: [6, 60], letterMs: [200, 3000], root: [0, 11] };
  for (const [k, [a, b]] of Object.entries(nums)) if (c[k] != null && Number.isFinite(+c[k])) out[k] = clamp(+c[k], a, b);
  if (c.torch) out.torch = true;
  if (c.sweep) out.sweep = true;
  if (c.fx === 'image') {
    const w = c.w | 0, h = c.h | 0;
    if (w < 1 || h < 1 || w * h > 48 * 27 || typeof c.px !== 'string' || Buffer.from(c.px, 'base64').length !== w * h * 3) return null;
    Object.assign(out, { w, h, px: c.px });
  }
  if (c.label) out.label = String(c.label).slice(0, 40);
  return out;
}

class LightDesk {
  constructor(ctx) {
    // ctx: { now, crowd, phones() -> iterable of ws, send(ws, obj), broadcast(roles, obj), osc(addr, args), showsDir, signupsFile, epoch, leadMs }
    this.ctx = ctx;
    this.cue = { fx: 'black', t0: ctx.now(), label: 'Off' };
    this.prevCue = null;
    this.vote = null;
    this.duets = [];
    this.golden = null;
    this.mapping = null;
    this.show = null;
    this.showTimers = [];
    this.nextIdx = 1;
    this.log = { energy: [], cues: [], peak: 0, lastEnergyAt: 0, texts: 0 };
    this.lead = ctx.leadMs || 150; // cues start this far in the future, so every phone has them in time
    this.pixelLast = new Map();
  }

  // ---------- phones ----------
  attach(ws, params) {
    ws.node = { idx: this.nextIdx++, zone: null, calm: false, torch: false, vote: null, stats: { cues: 0, votes: 0, golden: false, duet: false, constellations: [] }, joinedAt: this.ctx.now() };
    // Section QR codes carry the phone's part of the room: ?z=col.row.cols.rows (and an optional name).
    const z = /^(\d{1,2})\.(\d{1,2})\.(\d{1,2})\.(\d{1,2})$/.exec(params.get('z') || '');
    if (z) {
      const [col, row, cols, rows] = z.slice(1).map(Number);
      if (cols > 0 && rows > 0 && col < cols && row < rows) {
        ws.node.zone = { col, row, cols, rows, name: String(params.get('zn') || '').slice(0, 30) || null };
        const pos = { x: (col + 0.15 + Math.random() * 0.7) / cols, y: (row + 0.15 + Math.random() * 0.7) / rows };
        this.ctx.crowd.input(ws.id, { type: 'pos', x: pos.x, y: pos.y }, this.ctx.now());
      }
    }
    this.sendNode(ws);
    this.ctx.send(ws, { type: 'cue', cue: this.cue, prev: this.prevCue });
    if (this.vote) this.ctx.send(ws, { type: 'vote', vote: this.publicVote() });
    if (this.show) this.ctx.send(ws, { type: 'show', show: this.show });
  }
  sendNode(ws) {
    const c = this.ctx.crowd.clients.get(ws.id);
    this.ctx.send(ws, { type: 'node', idx: ws.node.idx, zone: ws.node.zone, pos: c ? c.pos : null, mapped: !!ws.node.mapped });
  }
  onPhone(ws, msg) {
    const now = this.ctx.now();
    switch (msg.type) {
      case 'clock': if (Number.isFinite(msg.c)) this.ctx.send(ws, { type: 'clock', c: msg.c, s: now }); break;
      case 'prefs':
        ws.node.calm = !!msg.calm;
        ws.node.torch = !!msg.torch;
        break;
      case 'vote':
        if (this.vote && msg.id === this.vote.id && Number.isInteger(msg.choice) && msg.choice >= 0 && msg.choice < this.vote.options.length) {
          if (ws.node.vote == null) ws.node.stats.votes++;
          ws.node.vote = msg.choice;
        }
        break;
      case 'duetFound': this.duetFound(ws); break;
      case 'signup': this.signup(msg, ws); break;
      default: return false;
    }
    return true;
  }
  phoneCount() { let n = 0; for (const _ of this.ctx.phones()) n++; return n; } // eslint-disable-line no-unused-vars

  // ---------- cues ----------
  setCue(raw) {
    const c = cleanCue(raw);
    if (!c) return null;
    c.t0 = this.ctx.now() + this.lead;
    this.prevCue = this.cue;
    this.cue = c;
    this.pixelLast.clear();
    for (const ws of this.ctx.phones()) ws.node.stats.cues++;
    this.log.cues.push({ t: c.t0, fx: c.fx, label: c.label || null, color: c.color || null });
    if (this.log.cues.length > 500) this.log.cues.shift();
    this.ctx.broadcast(['phone', 'screen', 'control'], { type: 'cue', cue: c, prev: this.prevCue });
    this.ctx.osc('/lights/cue', [FX.FX.indexOf(c.fx) / (FX.FX.length - 1)]);
    return c;
  }

  // Live pixels from the desk (Art-Net / sACN): each phone gets the colour of its pixel when it changes.
  onPixels(grid) {
    if (this.cue.fx !== 'pixel') return;
    const now = this.ctx.now();
    for (const ws of this.ctx.phones()) {
      const c = this.ctx.crowd.clients.get(ws.id);
      if (!c) continue;
      const col = grid.at(c.pos.x, c.pos.y);
      const last = this.pixelLast.get(ws.id);
      if (last && now - last.at < 50) continue; // 20 updates a second at most
      if (last && Math.abs(last.c[0] - col[0]) + Math.abs(last.c[1] - col[1]) + Math.abs(last.c[2] - col[2]) < 6 && now - last.at < 1000) continue;
      this.pixelLast.set(ws.id, { c: col, at: now });
      this.ctx.send(ws, { type: 'px', c: col, at: now + 40 });
    }
  }

  // ---------- camera mapping ----------
  startMapping(frameMs) {
    const phones = [...this.ctx.phones()];
    const p = Mapper.plan(Math.max(1, this.nextIdx), num(frameMs, 200, 100, 600));
    const t0 = this.ctx.now() + 2500;
    this.mapping = { plan: p, t0, count: phones.length, endsAt: t0 + p.frames * p.frameMs };
    for (const ws of phones) this.ctx.send(ws, { type: 'map', idx: ws.node.idx, t0, plan: p });
    this.ctx.broadcast(['control', 'screen'], { type: 'mapPlan', t0, plan: p, maxIdx: this.nextIdx, count: phones.length });
    return this.mapping;
  }
  applyMapping(points) {
    if (!Array.isArray(points)) return 0;
    const byIdx = new Map();
    for (const ws of this.ctx.phones()) byIdx.set(ws.node.idx, ws);
    let n = 0;
    for (const p of points.slice(0, 5000)) {
      const ws = byIdx.get(p && p.idx);
      if (!ws || !Number.isFinite(p.x) || !Number.isFinite(p.y)) continue;
      this.ctx.crowd.input(ws.id, { type: 'pos', x: clamp(p.x, 0, 1), y: clamp(p.y, 0, 1) }, this.ctx.now());
      ws.node.mapped = true;
      this.sendNode(ws);
      n++;
    }
    this.mapping = null;
    this.ctx.broadcast(['control'], { type: 'mapDone', placed: n });
    return n;
  }

  // ---------- golden ticket ----------
  pickGolden(note) {
    const phones = [...this.ctx.phones()];
    if (!phones.length) return null;
    const ws = phones[crypto.randomInt(phones.length)];
    const c = this.ctx.crowd.clients.get(ws.id);
    const g = { code: code(4), note: String(note || 'Show this screen at the merch table.').slice(0, 120), at: this.ctx.now(), pos: c ? c.pos : null, zone: ws.node.zone && ws.node.zone.name };
    this.golden = g;
    ws.node.stats.golden = true;
    this.ctx.send(ws, { type: 'golden', code: g.code, note: g.note });
    this.ctx.broadcast(['screen'], { type: 'golden', pos: g.pos, zone: g.zone });
    this.ctx.broadcast(['control'], { type: 'golden', code: g.code, zone: g.zone, pos: g.pos });
    this.ctx.osc('/golden', [1]);
    return g;
  }

  // ---------- votes ----------
  startVote(v) {
    const options = (Array.isArray(v && v.options) ? v.options : []).slice(0, 4).map((o, i) => ({
      label: String((o && o.label) || `Option ${i + 1}`).slice(0, 24),
      color: COLOR_RE.test(o && o.color) ? o.color : ['#ff5f6d', '#4a9bff', '#5fe08a', '#ffd23f'][i],
      cue: o && o.cue ? cleanCue(o.cue) : null,
    }));
    if (options.length < 2) return null;
    for (const ws of this.ctx.phones()) ws.node.vote = null;
    const seconds = num(v.seconds, 20, 5, 300);
    this.vote = { id: code(6), question: String(v.question || 'Pick one').slice(0, 80), options, endsAt: this.ctx.now() + seconds * 1000, showOnCrowd: v.showOnCrowd !== false };
    this.ctx.broadcast(['phone', 'screen', 'control'], { type: 'vote', vote: this.publicVote() });
    if (this.vote.showOnCrowd) this.setCue({ fx: 'vote', colors: options.map((o) => o.color), color: '#ffffff', label: 'Vote' });
    return this.vote;
  }
  publicVote() { const v = this.vote; return v && { id: v.id, question: v.question, options: v.options.map((o) => ({ label: o.label, color: o.color })), endsAt: v.endsAt }; }
  tally() {
    if (!this.vote) return null;
    const counts = new Array(this.vote.options.length).fill(0);
    for (const ws of this.ctx.phones()) if (ws.node.vote != null) counts[ws.node.vote]++;
    return counts;
  }
  endVote() {
    if (!this.vote) return null;
    const counts = this.tally();
    const total = counts.reduce((a, b) => a + b, 0);
    const winner = total ? counts.indexOf(Math.max(...counts)) : -1;
    const v = this.vote;
    this.vote = null;
    this.ctx.broadcast(['phone', 'screen', 'control'], { type: 'voteEnd', id: v.id, winner, counts, options: v.options.map((o) => ({ label: o.label, color: o.color })) });
    if (winner >= 0) {
      this.ctx.osc('/vote/winner', [winner]);
      counts.forEach((c, i) => this.ctx.osc(`/vote/share/${i + 1}`, [total ? c / total : 0]));
      const o = v.options[winner];
      this.setCue(o.cue || { fx: 'pulse', color: o.color, bpm: 120, label: `Vote: ${o.label}` });
    }
    return { winner, counts };
  }

  // ---------- duets ----------
  startDuets(pairs) {
    const want = num(pairs, 5, 1, 50);
    const phones = [...this.ctx.phones()].filter((ws) => !ws.node.duet);
    for (let i = phones.length - 1; i > 0; i--) { const j = crypto.randomInt(i + 1); [phones[i], phones[j]] = [phones[j], phones[i]]; }
    const pos = (ws) => (this.ctx.crowd.clients.get(ws.id) || {}).pos || { x: 0.5, y: 0.5 };
    const made = [];
    const used = new Set();
    for (const a of phones) {
      if (made.length >= want) break;
      if (used.has(a)) continue;
      // The partner is the farthest unpaired phone among a sample: far enough to make finding them a quest.
      let best = null, bestD = -1;
      for (let k = 0, tries = 0; k < phones.length && tries < 40; k++) {
        const b = phones[k];
        if (b === a || used.has(b)) continue;
        tries++;
        const d = Math.hypot(pos(a).x - pos(b).x, pos(a).y - pos(b).y);
        if (d > bestD) { bestD = d; best = b; }
      }
      if (!best) break;
      used.add(a); used.add(best);
      const n = this.duets.length + made.length;
      const pair = { id: code(5), a, b: best, mark: DUET_MARKS[n % DUET_MARKS.length] + DUET_MARKS[(n * 3 + 1) % DUET_MARKS.length], color: ['#ff5fa2', '#8be9ff', '#ffd23f', '#5fe08a', '#b05bff', '#ff6a2b'][n % 6], pattern: DUET_PATTERNS[n % DUET_PATTERNS.length], t0: this.ctx.now(), found: new Map(), done: false };
      made.push(pair);
    }
    for (const p of made) {
      for (const [me, other] of [[p.a, p.b], [p.b, p.a]]) {
        me.node.duet = p;
        const hint = directionHint(pos(me), pos(other));
        this.ctx.send(me, { type: 'duet', id: p.id, mark: p.mark, color: p.color, pattern: p.pattern, t0: p.t0, hint });
      }
    }
    this.duets.push(...made);
    this.broadcastDuets();
    return made.length;
  }
  duetFound(ws) {
    const p = ws.node.duet;
    if (!p || p.done) return;
    const now = this.ctx.now();
    p.found.set(ws, now);
    const other = p.a === ws ? p.b : p.a;
    const t = p.found.get(other);
    if (t && now - t < 20000) {
      p.done = true;
      p.a.node.stats.duet = true; p.b.node.stats.duet = true;
      for (const w of [p.a, p.b]) this.ctx.send(w, { type: 'duetDone', id: p.id });
      this.ctx.osc('/duet/found', [this.duets.filter((d) => d.done).length]);
    } else this.ctx.send(ws, { type: 'duetWaiting', id: p.id });
    this.broadcastDuets();
  }
  dropPhone(ws) {
    const p = ws.node && ws.node.duet;
    if (p && !p.done) {
      const other = p.a === ws ? p.b : p.a;
      this.ctx.send(other, { type: 'duetCancelled', id: p.id });
      other.node.duet = null;
      this.duets = this.duets.filter((d) => d !== p);
      this.broadcastDuets();
    }
  }
  endDuets() {
    for (const p of this.duets) if (!p.done) for (const w of [p.a, p.b]) { this.ctx.send(w, { type: 'duetCancelled', id: p.id }); w.node.duet = null; }
    this.duets = [];
    this.broadcastDuets();
  }
  broadcastDuets() {
    const pos = (ws) => (this.ctx.crowd.clients.get(ws.id) || {}).pos || null;
    this.ctx.broadcast(['screen', 'control'], { type: 'duets', pairs: this.duets.map((p) => ({ id: p.id, a: pos(p.a), b: pos(p.b), color: p.color, done: p.done, mark: p.mark })) });
  }

  // ---------- keepsakes ----------
  tickLog(state) {
    const now = this.ctx.now();
    this.log.peak = Math.max(this.log.peak, state.count);
    if (now - this.log.lastEnergyAt >= 10000) {
      this.log.lastEnergyAt = now;
      this.log.energy.push(+state.energy.toFixed(2));
      if (this.log.energy.length > 2000) this.log.energy.shift();
    }
  }
  sendKeepsakes(title, venue, signups) {
    const date = new Date(this.ctx.now()).toISOString().slice(0, 10);
    let n = 0;
    for (const ws of this.ctx.phones()) {
      const c = this.ctx.crowd.clients.get(ws.id);
      const s = ws.node.stats;
      this.ctx.send(ws, { type: 'keepsake', data: {
        title: String(title || 'Crowd × Cosmos').slice(0, 60), venue: venue && venue.name, date, energy: this.log.energy.slice(-360), peak: this.log.peak,
        you: { pos: c ? c.pos : null, cues: s.cues, votes: s.votes, golden: s.golden, duet: s.duet, constellations: s.constellations.slice(-5), sign: c ? c.sign : null, minutes: Math.round((this.ctx.now() - ws.node.joinedAt) / 60000) },
        signups: !!signups,
      } });
      n++;
    }
    return n;
  }
  signup(msg, ws) {
    if (!this.ctx.signupsFile || ws.node.signedUp) return;
    const email = String(msg.email || '').trim().slice(0, 120);
    if (!msg.consent || !/^[^\s@,;"]+@[^\s@,;"]+\.[a-z]{2,}$/i.test(email)) { this.ctx.send(ws, { type: 'signupAck', ok: false }); return; }
    fs.mkdirSync(path.dirname(this.ctx.signupsFile), { recursive: true });
    fs.appendFileSync(this.ctx.signupsFile, `${new Date(this.ctx.now()).toISOString()},${email}\n`);
    ws.node.signedUp = true;
    this.ctx.send(ws, { type: 'signupAck', ok: true });
  }

  // ---------- show files (a timeline of cues the phones also keep, in case the network drops) ----------
  listShows() {
    const dir = this.ctx.showsDir;
    if (!dir || !fs.existsSync(dir)) return [];
    return fs.readdirSync(dir).filter((f) => f.endsWith('.json')).map((f) => f.replace(/\.json$/, ''));
  }
  playShow(name) {
    const file = path.join(this.ctx.showsDir, path.basename(String(name)) + '.json');
    if (!fs.existsSync(file)) return null;
    let raw;
    try { raw = JSON.parse(fs.readFileSync(file, 'utf8')); } catch (e) { return null; }
    const cues = (raw.cues || []).map((c) => ({ at: num(c.at, 0, 0, 36000), cue: cleanCue(c) })).filter((c) => c.cue).sort((a, b) => a.at - b.at);
    this.stopShow();
    const start = this.ctx.now() + 1000;
    this.show = { name: String(raw.name || name).slice(0, 60), start, epoch: this.ctx.epoch, cues: cues.map((c) => Object.assign({ at: c.at }, c.cue)) };
    this.ctx.broadcast(['phone', 'control'], { type: 'show', show: this.show });
    for (const c of cues) this.showTimers.push(setTimeout(() => this.setCue(c.cue), Math.max(0, start + c.at * 1000 - this.lead - this.ctx.now())));
    return this.show;
  }
  stopShow() {
    for (const t of this.showTimers) clearTimeout(t);
    this.showTimers = [];
    if (this.show) { this.show = null; this.ctx.broadcast(['phone', 'control'], { type: 'show', show: null }); }
  }

  snapshot() {
    return { cue: this.cue, vote: this.publicVote(), tally: this.tally(), duets: this.duets.length, duetsFound: this.duets.filter((d) => d.done).length, golden: this.golden && { code: this.golden.code, zone: this.golden.zone }, mapping: this.mapping, show: this.show && { name: this.show.name, start: this.show.start }, shows: this.listShows() };
  }
}

// Where is the other phone, in words the audience understands (facing the stage)?
function directionHint(me, other) {
  const dx = other.x - me.x, dy = other.y - me.y;
  const parts = [];
  if (dy < -0.12) parts.push('toward the stage');
  else if (dy > 0.12) parts.push('toward the back');
  if (dx < -0.12) parts.push('on your left');
  else if (dx > 0.12) parts.push('on your right');
  const dist = Math.hypot(dx, dy);
  return { text: parts.length ? parts.join(', ') : 'somewhere near you', far: dist > 0.5, angle: Math.atan2(dx, -dy) };
}

module.exports = { LightDesk, cleanCue, directionHint };
