#!/usr/bin/env node
// Crowd × Cosmos show server.
//   Phones open /           -> join page (tilt, tap, hum, heartbeat, birthday, spot in the room)
//   The big screen opens /screen
//   The operator opens /control?key=...
//   Earth feeds (live-world data art) live under /earth/
// Config via env: PORT (8080), HOST, PUBLIC_URL, CONTROL_KEY, OSC (host:port, e.g. 127.0.0.1:7000),
// VENUE_LAT, VENUE_LON, VENUE_NAME, HTTPS=1 (uses certs/key.pem + certs/cert.pem).
const http = require('http');
const https = require('https');
const fs = require('fs');
const path = require('path');
const os = require('os');
const crypto = require('crypto');
const dgram = require('dgram');
const { WebSocketServer } = require('ws');
const QRCode = require('qrcode');
const { Crowd } = require('./lib/crowd.js');
const osc = require('./lib/osc.js');

const VERSION = require('./package.json').version;
const PUBLIC = path.join(__dirname, 'public');
const RECORDINGS = path.join(__dirname, 'recordings');

const MODES = ['crowd', 'sky', 'heart', 'constellations', 'moon', 'chant', 'signs'];
const MIME = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css', '.svg': 'image/svg+xml', '.json': 'application/json', '.png': 'image/png', '.jsonl': 'application/x-ndjson', '.webmanifest': 'application/manifest+json' };

function createShow(opts) {
  opts = Object.assign({
    port: +(process.env.PORT || 8080),
    host: process.env.HOST || '0.0.0.0',
    publicUrl: process.env.PUBLIC_URL || '',
    controlKey: process.env.CONTROL_KEY || crypto.randomBytes(4).toString('hex'),
    osc: process.env.OSC || '',
    https: process.env.HTTPS === '1',
    venue: { lat: +(process.env.VENUE_LAT || 34.0522), lon: +(process.env.VENUE_LON || -118.2437), name: process.env.VENUE_NAME || 'Los Angeles' },
    record: process.env.RECORD !== '0',
    recordingsDir: process.env.RECORDINGS_DIR || RECORDINGS,
    now: () => Date.now(),
    tickMs: 50,
    quiet: false,
  }, opts || {});

  const crowd = new Crowd(opts.crowd);
  const show = { mode: 'crowd', venue: opts.venue, startedAt: opts.now(), recording: null };
  const sockets = { phone: new Set(), screen: new Set(), control: new Set() };

  // ---------- HTTP ----------
  function lanUrl() {
    if (opts.publicUrl) return opts.publicUrl.replace(/\/$/, '');
    const scheme = opts.https ? 'https' : 'http';
    for (const list of Object.values(os.networkInterfaces())) {
      for (const a of list || []) if (a.family === 'IPv4' && !a.internal) return `${scheme}://${a.address}:${server.address().port}`;
    }
    return `${scheme}://localhost:${server.address().port}`;
  }

  async function handle(req, res) {
    const url = new URL(req.url, 'http://x');
    let p = decodeURIComponent(url.pathname);
    if (p === '/api/info') return json(res, { version: VERSION, mode: show.mode, modes: MODES, venue: show.venue, joinUrl: lanUrl(), count: crowd.clients.size, recording: show.recording && path.basename(show.recording) });
    if (p === '/qr.svg') {
      const svg = await QRCode.toString(url.searchParams.get('u') || lanUrl(), { type: 'svg', margin: 1, color: { dark: '#ffffffff', light: '#00000000' } });
      res.writeHead(200, { 'content-type': 'image/svg+xml', 'cache-control': 'no-store' });
      return res.end(svg);
    }
    if (p === '/api/recordings') {
      const files = fs.existsSync(opts.recordingsDir) ? fs.readdirSync(opts.recordingsDir).filter((f) => f.endsWith('.jsonl')).sort().reverse() : [];
      return json(res, files.map((f) => ({ name: f, bytes: fs.statSync(path.join(opts.recordingsDir, f)).size })));
    }
    if (p.startsWith('/recordings/')) {
      const name = path.basename(p);
      const file = path.join(opts.recordingsDir, name);
      if (!name.endsWith('.jsonl') || !fs.existsSync(file)) return notFound(res);
      res.writeHead(200, { 'content-type': MIME['.jsonl'] });
      return fs.createReadStream(file).pipe(res);
    }
    if (p === '/') p = '/phone.html';
    if (p === '/screen') p = '/screen.html';
    if (p === '/control') p = '/control.html';
    if (p === '/replay') p = '/replay.html';
    if (p === '/earth' || p === '/earth/') p = '/earth/index.html';
    const file = path.normalize(path.join(PUBLIC, p));
    if (!file.startsWith(PUBLIC + path.sep)) return notFound(res);
    fs.stat(file, (err, st) => {
      if (err || !st.isFile()) return notFound(res);
      res.writeHead(200, { 'content-type': MIME[path.extname(file)] || 'application/octet-stream', 'cache-control': 'no-cache' });
      fs.createReadStream(file).pipe(res);
    });
  }
  const json = (res, obj) => { res.writeHead(200, { 'content-type': 'application/json', 'cache-control': 'no-store' }); res.end(JSON.stringify(obj)); };
  const notFound = (res) => { res.writeHead(404, { 'content-type': 'text/plain' }); res.end('Not found'); };

  let server;
  if (opts.https) {
    const dir = path.join(__dirname, 'certs');
    server = https.createServer({ key: fs.readFileSync(path.join(dir, 'key.pem')), cert: fs.readFileSync(path.join(dir, 'cert.pem')) }, handle);
  } else {
    server = http.createServer(handle);
  }

  // ---------- WebSocket ----------
  const wss = new WebSocketServer({ server, path: '/ws', maxPayload: 4096 });
  wss.on('connection', (ws, req) => {
    const url = new URL(req.url, 'http://x');
    const role = url.searchParams.get('role');
    if (role === 'control' && url.searchParams.get('key') !== opts.controlKey) { ws.close(4001, 'bad key'); return; }
    if (!sockets[role]) { ws.close(4000, 'bad role'); return; }
    if (role === 'phone' && sockets.phone.size >= 3000) { ws.close(4002, 'full'); return; }
    const id = role === 'phone' ? (cleanId(url.searchParams.get('id')) || crypto.randomBytes(6).toString('hex')) : null;
    ws.role = role; ws.id = id; ws.budget = 60; ws.isAlive = true;
    sockets[role].add(ws);
    if (role === 'phone') crowd.join(id, opts.now());
    send(ws, { type: 'hello', id, mode: show.mode, venue: show.venue, version: VERSION, modes: MODES });

    ws.on('pong', () => { ws.isAlive = true; });
    ws.on('message', (data) => {
      if (--ws.budget < 0) return; // rate limit: ~60 messages per second
      let msg;
      try { msg = JSON.parse(data); } catch { return; }
      if (!msg || typeof msg.type !== 'string') return;
      if (role === 'phone') crowd.input(id, msg, opts.now());
      else if (role === 'control') onControl(msg);
    });
    ws.on('close', () => {
      sockets[role].delete(ws);
      if (role === 'phone') crowd.leave(id);
    });
  });

  function onControl(msg) {
    if (msg.type === 'mode' && MODES.includes(msg.mode)) setMode(msg.mode);
    if (msg.type === 'venue' && isFinite(msg.lat) && isFinite(msg.lon)) {
      show.venue = { lat: clamp(+msg.lat, -90, 90), lon: clamp(+msg.lon, -180, 180), name: String(msg.name || '').slice(0, 60) || show.venue.name };
      broadcast(['screen', 'phone', 'control'], { type: 'venue', venue: show.venue });
    }
    if (msg.type === 'signs') { if (msg.on) crowd.startSignCycle(opts.now()); else crowd.stopSignCycle(); }
    if (msg.type === 'key' && isFinite(msg.root)) crowd.opts.root = ((Math.round(msg.root) % 12) + 12) % 12;
    if (msg.type === 'scale' && typeof msg.scale === 'string') crowd.opts.scale = msg.scale;
  }

  function setMode(mode) {
    show.mode = mode;
    if (mode === 'signs') crowd.startSignCycle(opts.now()); else crowd.stopSignCycle();
    broadcast(['screen', 'phone', 'control'], { type: 'mode', mode });
  }

  function send(ws, obj) { if (ws.readyState === 1) ws.send(JSON.stringify(obj)); }
  function broadcast(roles, obj) {
    const s = JSON.stringify(obj);
    for (const r of roles) for (const ws of sockets[r]) if (ws.readyState === 1) ws.send(s);
  }

  // ---------- Tick: aggregate, broadcast, record, OSC ----------
  let oscSock = null, oscHost = null, oscPort = 0;
  if (opts.osc) {
    const [h, p] = opts.osc.split(':');
    oscHost = h || '127.0.0.1'; oscPort = +p || 7000;
    oscSock = dgram.createSocket('udp4');
  }
  let lastSign = null, lastRecord = 0, tickCount = 0, recStream = null;

  function tick() {
    const now = opts.now();
    const state = crowd.tick(now);
    state.mode = show.mode;
    tickCount++;
    broadcast(['screen'], { type: 'state', state });
    if (tickCount % 5 === 0) broadcast(['control'], { type: 'state', state: { count: state.count, energy: state.energy, bpm: state.bpm, chord: state.chord, constellations: state.constellations.length, mode: show.mode, currentSign: state.currentSign } });
    for (const ws of sockets.phone) ws.budget = Math.min(60, ws.budget + 3);

    if (state.currentSign !== lastSign) {
      lastSign = state.currentSign;
      for (const ws of sockets.phone) {
        const c = crowd.clients.get(ws.id);
        send(ws, { type: 'sign', sign: lastSign, yours: !!(c && c.sign === lastSign && lastSign != null) });
      }
    }
    // Let each phone in a fresh constellation know, so it can glow.
    for (const k of state.constellations) {
      if (k.age < opts.tickMs * 1.5) for (const ws of sockets.phone) if (k.ids.includes(ws.id)) send(ws, { type: 'constellation', name: k.name });
    }

    if (oscSock && tickCount % 2 === 0) {
      const msgs = [['/crowd/energy', state.energy], ['/crowd/count', state.count], ['/crowd/tilt/x', (state.tilt.x + 1) / 2], ['/crowd/tilt/y', (state.tilt.y + 1) / 2], ['/crowd/bpm', state.bpm / 200], ['/crowd/voices', Math.min(1, state.voices.length / 20)]];
      for (const [addr, v] of msgs) oscSock.send(osc.encode(addr, [v]), oscPort, oscHost);
    }

    // A room empty for 30 minutes ends the night: the next crowd starts a new recording.
    if (recStream && state.count === 0 && now - lastRecord > 30 * 60000) { recStream.end(); recStream = null; }
    if (opts.record && now - lastRecord >= 1000 && state.count > 0) {
      lastRecord = now;
      if (!recStream) {
        fs.mkdirSync(opts.recordingsDir, { recursive: true });
        show.recording = path.join(opts.recordingsDir, new Date(now).toISOString().replace(/[:.]/g, '-') + '.jsonl');
        recStream = fs.createWriteStream(show.recording, { flags: 'a' });
        recStream.write(JSON.stringify({ kind: 'meta', version: VERSION, venue: show.venue, startedAt: now }) + '\n');
      }
      recStream.write(JSON.stringify({ t: now, mode: show.mode, n: state.count, e: state.energy, tx: state.tilt.x, ty: state.tilt.y, bpm: state.bpm, chord: state.chord.name, v: state.voices.length, k: state.constellations.length, taps: state.ripples.filter((r) => r.age < 1000).length, s: state.signs }) + '\n');
    }
  }

  const tickTimer = setInterval(tick, opts.tickMs);
  const pingTimer = setInterval(() => {
    for (const ws of wss.clients) { if (!ws.isAlive) { ws.terminate(); continue; } ws.isAlive = false; ws.ping(); }
  }, 15000);

  return {
    crowd, show, server, setMode, opts,
    listen() {
      return new Promise((resolve) => server.listen(opts.port, opts.host, () => {
        if (!opts.quiet) {
          const base = lanUrl();
          console.log(`Crowd × Cosmos v${VERSION}`);
          console.log(`  Phones join:   ${base}/`);
          console.log(`  Big screen:    ${base}/screen`);
          console.log(`  Control:       ${base}/control?key=${opts.controlKey}`);
          console.log(`  Earth feeds:   ${base}/earth/`);
          console.log(`  Replay:        ${base}/replay`);
          if (oscSock) console.log(`  OSC out:       ${oscHost}:${oscPort}`);
          if (!opts.https && !opts.publicUrl) console.log('  Note: phones need HTTPS for the mic, camera and tilt. Tapping works over plain HTTP. See README.');
        }
        resolve(this);
      }));
    },
    close() {
      clearInterval(tickTimer); clearInterval(pingTimer);
      if (recStream) recStream.end();
      if (oscSock) oscSock.close();
      for (const ws of wss.clients) ws.terminate();
      wss.close();
      return new Promise((r) => server.close(r));
    },
  };
}

function cleanId(s) { return s && /^[a-zA-Z0-9_-]{4,40}$/.test(s) ? s : null; }
function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }

module.exports = { createShow, MODES };

if (require.main === module) createShow().listen();
