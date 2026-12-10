// Text-in: words and sentences from the audience, by phone page or by SMS.
// Every message passes a filter (length, links, phone numbers, a blocklist), then either waits for
// the operator to approve it (review mode, the default) or goes straight out (auto mode).
// Approved messages are sent to whichever destinations ("routes") are switched on.
const crypto = require('crypto');
const fs = require('fs');
const { EventEmitter } = require('events');

// Control and invisible characters (built from code points so no odd characters sit in this file).
const INVISIBLE = new RegExp('[' + [[0, 31], [127, 159], [0x200b, 0x200f], [0x2028, 0x202e], [0x2060, 0x206f], [0xfeff, 0xfeff]]
  .map(([a, b]) => escapeCp(a) + '-' + escapeCp(b)).join('') + ']', 'g');
function escapeCp(n) { return '\\u' + n.toString(16).padStart(4, '0'); }

const ROUTES = {
  screen: 'Big screen: message card',
  cloud: 'Big screen: word cloud',
  crowd: 'Scroll across the crowd\'s phones',
  phones: 'Pop up on every phone',
  color: 'Tint the crowd lights',
  osc: 'OSC to Resolume (/text/…)',
};

// A starting list. Venues add their own words in blocklist.txt (one per line).
const BASE_BLOCK = ['fuck', 'fuk', 'shit', 'cunt', 'bitch', 'dick', 'cock', 'pussy', 'whore', 'slut', 'fag', 'nigg', 'retard', 'rape', 'nazi', 'kike', 'spic', 'chink', 'tranny', 'kill yourself', 'kys'];

const MOODS = [
  [/\b(love|heart|kiss|babe|♥|<3)\b/i, '#ff5fa2', 'love'],
  [/\b(fire|hot|lit|burn|flame|heat)\b/i, '#ff6a2b', 'fire'],
  [/\b(chill|calm|ocean|sea|wave|blue|rain)\b/i, '#4a9bff', 'calm'],
  [/\b(dance|party|rave|bass|drop|jump)\b/i, '#b05bff', 'party'],
  [/\b(sun|happy|joy|smile|gold|shine)\b/i, '#ffd23f', 'joy'],
  [/\b(moon|star|stars|cosmos|space|night|sky)\b/i, '#8be9ff', 'cosmic'],
  [/\b(green|earth|tree|forest|grow)\b/i, '#5fe08a', 'earth'],
];

function normalizeForFilter(s) {
  return s.toLowerCase()
    .replace(/[0@4]/g, (c) => ({ 0: 'o', '@': 'a', 4: 'a' }[c]))
    .replace(/[1!|]/g, 'i').replace(/3/g, 'e').replace(/[5$]/g, 's').replace(/7/g, 't')
    .replace(/[^a-z ]/g, '')
    .replace(/(.)\1{2,}/g, '$1$1');
}

function moodOf(text) {
  for (const [re, color, mood] of MOODS) if (re.test(text)) return { color, mood };
  // No keyword: a steady colour from the words themselves.
  let h = 0;
  for (const ch of text.toLowerCase()) h = (h * 31 + ch.charCodeAt(0)) >>> 0;
  const hue = h % 360;
  return { color: hslHex(hue, 0.85, 0.6), mood: 'other' };
}
function hslHex(h, s, l) {
  const a = s * Math.min(l, 1 - l);
  const f = (n) => { const k = (n + h / 30) % 12; return Math.round(255 * (l - a * Math.max(-1, Math.min(k - 3, 9 - k, 1)))).toString(16).padStart(2, '0'); };
  return '#' + f(0) + f(8) + f(4);
}

// Twilio signs each webhook: base64(HMAC-SHA1(authToken, url + each param name and value, sorted by name)).
function twilioSignature(authToken, url, params) {
  const data = url + Object.keys(params).sort().map((k) => k + params[k]).join('');
  return crypto.createHmac('sha1', authToken).update(Buffer.from(data, 'utf8')).digest('base64');
}
function safeEqual(a, b) {
  const x = Buffer.from(String(a)), y = Buffer.from(String(b));
  return x.length === y.length && crypto.timingSafeEqual(x, y);
}

class TextDesk extends EventEmitter {
  constructor(opts) {
    super();
    this.opts = Object.assign({ mode: 'review', maxLen: 120, perSenderMs: 8000, perSenderMax: 12, routes: ['screen', 'cloud', 'osc'], blocklistFile: null, now: () => Date.now() }, opts || {});
    this.mode = this.opts.mode;
    this.routes = new Set(this.opts.routes.filter((r) => ROUTES[r]));
    this.salt = crypto.randomBytes(16);
    this.senders = new Map(); // hashed sender -> { last, count }
    this.pending = [];
    this.recent = [];
    this.nextId = 1;
    this.block = BASE_BLOCK.slice();
    if (this.opts.blocklistFile && fs.existsSync(this.opts.blocklistFile)) {
      for (const line of fs.readFileSync(this.opts.blocklistFile, 'utf8').split('\n')) {
        const w = normalizeForFilter(line.trim());
        if (w) this.block.push(w);
      }
    }
    this.stats = { received: 0, approved: 0, rejected: 0, filtered: 0 };
  }
  // Senders are only ever kept as a salted hash that changes every time the server starts.
  senderKey(sender) { return crypto.createHash('sha256').update(this.salt).update(String(sender || 'anon')).digest('hex').slice(0, 12); }

  check(text) {
    if (typeof text !== 'string') return { ok: false, reason: 'empty' };
    // Drop control and invisible characters, collapse whitespace.
    let t = text.replace(INVISIBLE, ' ').replace(/\s+/g, ' ').trim();
    if (!t) return { ok: false, reason: 'empty' };
    if ([...t].length > this.opts.maxLen) return { ok: false, reason: `too long (${this.opts.maxLen} characters at most)` };
    if (/(https?:\/\/|www\.|\.(com|net|org|io|co|ly|gg|tv|me)\b|@[a-z0-9_]{2,}|\S+@\S+\.\S+)/i.test(t)) return { ok: false, reason: 'links, handles and emails are not shown' };
    if ((t.match(/\d/g) || []).length >= 7) return { ok: false, reason: 'phone numbers are not shown' };
    const norm = normalizeForFilter(t), squashed = norm.replace(/ /g, '');
    if (this.block.some((w) => (w.includes(' ') ? norm.includes(w) : squashed.includes(w)))) return { ok: false, reason: 'blocked word', filtered: true };
    return { ok: true, text: t };
  }

  submit({ text, source, sender }) {
    const now = this.opts.now();
    this.stats.received++;
    const key = this.senderKey(sender);
    const s = this.senders.get(key) || { last: -Infinity, count: 0 };
    if (now - s.last < this.opts.perSenderMs) return { ok: false, status: 'slow', reason: 'one message every few seconds, please' };
    if (s.count >= this.opts.perSenderMax) return { ok: false, status: 'limit', reason: 'that\'s the most messages one person can send tonight' };
    const c = this.check(text);
    if (!c.ok) {
      this.stats.rejected++;
      if (c.filtered) this.stats.filtered++;
      return { ok: false, status: 'rejected', reason: c.reason };
    }
    s.last = now; s.count++;
    this.senders.set(key, s);
    if (this.recent.concat(this.pending).some((m) => m.text.toLowerCase() === c.text.toLowerCase() && now - m.at < 60000)) return { ok: true, status: 'duplicate' };
    const mood = moodOf(c.text);
    const msg = { id: this.nextId++, text: c.text, words: c.text.split(' ').filter(Boolean), source: source || 'phone', sender: key.slice(0, 6), at: now, color: mood.color, mood: mood.mood, status: 'pending' };
    if (this.mode === 'auto') { this._approve(msg, [...this.routes]); return { ok: true, status: 'approved', msg }; }
    this.pending.push(msg);
    if (this.pending.length > 300) this.pending.shift();
    this.emit('pending', msg);
    return { ok: true, status: 'queued', msg };
  }

  approve(id, routes) {
    const i = this.pending.findIndex((m) => m.id === id);
    if (i < 0) return null;
    const [msg] = this.pending.splice(i, 1);
    return this._approve(msg, routes && routes.length ? routes.filter((r) => ROUTES[r]) : [...this.routes]);
  }
  reject(id) {
    const i = this.pending.findIndex((m) => m.id === id);
    if (i < 0) return null;
    const [msg] = this.pending.splice(i, 1);
    msg.status = 'rejected';
    this.stats.rejected++;
    this.emit('changed');
    return msg;
  }
  // Send an already approved message somewhere else (for example: scroll it across the crowd now).
  resend(id, routes) {
    const msg = this.recent.find((m) => m.id === id);
    if (!msg) return null;
    const r = (routes || []).filter((x) => ROUTES[x]);
    if (r.length) this.emit('route', msg, r);
    return msg;
  }
  _approve(msg, routes) {
    msg.status = 'approved';
    msg.routes = routes;
    this.stats.approved++;
    this.recent.unshift(msg);
    if (this.recent.length > 200) this.recent.pop();
    this.emit('route', msg, routes);
    this.emit('changed');
    return msg;
  }
  setMode(mode) { if (mode === 'auto' || mode === 'review') this.mode = mode; this.emit('changed'); }
  setRoutes(list) { this.routes = new Set((list || []).filter((r) => ROUTES[r])); this.emit('changed'); }
  // Word counts for the cloud.
  wordCounts(limit) {
    const stop = new Set(['the', 'a', 'an', 'and', 'or', 'to', 'of', 'in', 'on', 'is', 'it', 'i', 'you', 'we', 'my', 'me', 'this', 'that', 'for', 'with', 'are', 'be', 'so', 'at', 'im', "i'm", 'its']);
    const counts = new Map();
    for (const m of this.recent) for (const w of m.words) {
      const k = w.toLowerCase().replace(/[^\p{L}\p{N}'♥]/gu, '');
      if (k && !stop.has(k)) counts.set(k, (counts.get(k) || 0) + 1);
    }
    return [...counts.entries()].sort((a, b) => b[1] - a[1]).slice(0, limit || 60);
  }
  snapshot() {
    return { mode: this.mode, routes: [...this.routes], allRoutes: ROUTES, pending: this.pending.slice(-100), recent: this.recent.slice(0, 50), stats: this.stats };
  }
}

module.exports = { TextDesk, ROUTES, moodOf, twilioSignature, safeEqual, normalizeForFilter };
