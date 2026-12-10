#!/usr/bin/env node
// Crowd × Cosmos show server.
//   Phones open /           -> join page (tilt, tap, hum, heartbeat, birthday, spot in the room)
//   The big screen opens /screen
//   The operator opens /control?key=...
//   Earth feeds (live-world data art) live under /earth/
//   Phone lights: the light desk opens /lights?key=..., text-in moderation /texts?key=...,
//   the stage camera /mapper?key=..., the PA timecode /beacon?key=..., section QR codes /sections?key=...
// Config via env: PORT (8080), HOST, PUBLIC_URL, CONTROL_KEY, OSC (host:port, e.g. 127.0.0.1:7000),
// VENUE_LAT, VENUE_LON, VENUE_NAME, HTTPS=1 (uses certs/key.pem + certs/cert.pem),
// ARTNET=0 to stop listening for Art-Net, SACN=1 to also listen for sACN, PIXELS=16x9 (crowd pixel grid),
// ARTNET_UNIVERSE=0, SACN_UNIVERSE=1, TEXT_MODE=review|auto, TWILIO_AUTH_TOKEN (checks SMS webhooks),
// SIGNUPS=1 (lets phones join a mailing list at the end; saved to signups/signups.csv).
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
const { LightDesk } = require('./lib/lights.js');
const { TextDesk, twilioSignature, safeEqual } = require('./lib/texts.js');
const { LightInput } = require('./lib/artnet.js');

const VERSION = require('./package.json').version;
const PUBLIC = path.join(__dirname, 'public');
const RECORDINGS = path.join(__dirname, 'recordings');

const MODES = ['crowd', 'sky', 'heart', 'constellations', 'moon', 'chant', 'signs', 'lights', 'words'];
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
    artnet: process.env.ARTNET !== '0',
    sacn: process.env.SACN === '1',
    pixels: process.env.PIXELS || '16x9',
    artnetUniverse: +(process.env.ARTNET_UNIVERSE || 0),
    sacnUniverse: +(process.env.SACN_UNIVERSE || 1),
    artnetPort: 6454,
    sacnPort: 5568,
    textMode: process.env.TEXT_MODE || 'review',
    twilioToken: process.env.TWILIO_AUTH_TOKEN || '',
    signups: process.env.SIGNUPS === '1',
    signupsFile: path.join(__dirname, 'signups', 'signups.csv'),
    showsDir: path.join(__dirname, 'shows'),
    blocklistFile: path.join(__dirname, 'blocklist.txt'),
  }, opts || {});

  const crowd = new Crowd(opts.crowd);
  const show = { mode: 'crowd', venue: opts.venue, startedAt: opts.now(), recording: null };
  const sockets = { phone: new Set(), screen: new Set(), control: new Set() };
  const epoch = show.startedAt; // show time 0, used by the PA timecode

  // ---------- OSC ----------
  let oscSock = null, oscHost = null, oscPort = 0;
  if (opts.osc) {
    const [h, p] = opts.osc.split(':');
    oscHost = h || '127.0.0.1'; oscPort = +p || 7000;
    oscSock = dgram.createSocket('udp4');
  }
  const oscSend = (addr, args) => { if (oscSock) try { oscSock.send(osc.encode(addr, args), oscPort, oscHost); } catch (e) { /* ignore */ } };

  // ---------- phone lights, text-in, light input ----------
  const lights = new LightDesk({
    now: opts.now, crowd, epoch, leadMs: opts.leadMs,
    phones: () => sockets.phone, send: (ws, o) => send(ws, o), broadcast: (r, o) => broadcast(r, o), osc: oscSend,
    showsDir: opts.showsDir, signupsFile: opts.signups ? opts.signupsFile : null,
  });
  const texts = new TextDesk({ mode: opts.textMode, now: opts.now, blocklistFile: opts.blocklistFile });
  const [gc, gr] = String(opts.pixels).split('x').map((v) => Math.max(1, Math.min(64, +v || 0)));
  const lightIn = new LightInput({ artnet: opts.artnet, sacn: opts.sacn, universe: opts.artnetUniverse, sacnUniverse: opts.sacnUniverse, cols: gc || 16, rows: gr || 9, artnetPort: opts.artnetPort, sacnPort: opts.sacnPort });
  lightIn.on('error', (e) => { if (!opts.quiet) console.log(`  Light input: ${e.message} (another program may be using the port)`); });
  lightIn.on('frame', (grid) => lights.onPixels(grid));
  if (opts.artnet || opts.sacn) lightIn.start();

  const sse = new Set();
  texts.on('route', (msg, routes) => routeText(msg, routes));
  let textsDirty = false;
  texts.on('pending', () => { textsDirty = true; });
  texts.on('changed', () => { textsDirty = true; });
  function routeText(msg, routes) {
    const pub = { id: msg.id, text: msg.text, words: msg.words, color: msg.color, mood: msg.mood, source: msg.source, at: msg.at };
    lights.log.texts++;
    broadcast(['screen'], { type: 'text', msg: pub, routes, words: texts.wordCounts(60) });
    if (routes.includes('phones')) broadcast(['phone'], { type: 'text', text: msg.text, color: msg.color });
    if (routes.includes('crowd')) lights.setCue({ fx: 'text', text: msg.text, color: msg.color, style: msg.text.length <= 4 ? 'letters' : 'scroll', label: 'Text: ' + msg.text.slice(0, 20) });
    else if (routes.includes('color')) lights.setCue({ fx: 'pulse', color: msg.color, color2: '#000000', bpm: 100, fade: 800, label: 'Text colour: ' + msg.mood });
    if (routes.includes('osc')) {
      oscSend('/text/message', [msg.text]);
      oscSend('/text/mood', [msg.mood]);
      const [r, g, b] = [1, 3, 5].map((i) => parseInt(msg.color.slice(i, i + 2), 16) / 255);
      oscSend('/text/color', [r, g, b]);
      msg.words.slice(0, 20).forEach((w, i) => setTimeout(() => oscSend('/text/word', [w]), i * 250));
    }
    const line = `data: ${JSON.stringify(Object.assign({ routes }, pub))}\n\n`;
    for (const res of sse) res.write(line);
  }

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
    const keyOk = url.searchParams.get('key') === opts.controlKey;
    if (p === '/sms' && req.method === 'POST') return smsWebhook(req, res, url);
    if (p === '/api/text' && req.method === 'POST') {
      if (!keyOk) return forbidden(res);
      const body = await readBody(req, 4096);
      let text = '';
      try { text = JSON.parse(body).text; } catch (e) { text = body; }
      return json(res, texts.submit({ text: String(text || ''), source: 'api', sender: 'api:' + req.socket.remoteAddress }));
    }
    if (p === '/api/texts') { if (!keyOk) return forbidden(res); return json(res, texts.snapshot()); }
    if (p === '/api/texts/stream') {
      if (!keyOk) return forbidden(res);
      res.writeHead(200, { 'content-type': 'text/event-stream', 'cache-control': 'no-store', connection: 'keep-alive', 'access-control-allow-origin': '*' });
      res.write(': connected\n\n');
      sse.add(res);
      req.on('close', () => sse.delete(res));
      return;
    }
    if (p === '/api/lights') { if (!keyOk) return forbidden(res); return json(res, Object.assign(lights.snapshot(), { input: lightIn.status() })); }
    if (p === '/api/info') return json(res, { version: VERSION, mode: show.mode, modes: MODES, venue: show.venue, joinUrl: lanUrl(), count: crowd.clients.size, recording: show.recording && path.basename(show.recording) });
    if (p === '/qr.svg') {
      const ink = url.searchParams.get('ink') === 'dark' ? { dark: '#000000ff', light: '#ffffffff' } : { dark: '#ffffffff', light: '#00000000' };
      const svg = await QRCode.toString((url.searchParams.get('u') || lanUrl()).slice(0, 500), { type: 'svg', margin: 1, color: ink });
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
    if (['/lights', '/texts', '/mapper', '/beacon', '/sections'].includes(p)) p = p + '.html';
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
  const forbidden = (res) => { res.writeHead(403, { 'content-type': 'text/plain' }); res.end('This needs the control key (?key=...)'); };
  function readBody(req, limit) {
    return new Promise((resolve) => {
      let size = 0; const parts = [];
      req.on('data', (d) => { size += d.length; if (size <= limit) parts.push(d); });
      req.on('end', () => resolve(Buffer.concat(parts).toString('utf8')));
      req.on('error', () => resolve(''));
    });
  }
  // Twilio (or any SMS service that posts form fields Body and From) sends texts here.
  async function smsWebhook(req, res, url) {
    const body = await readBody(req, 8192);
    const params = Object.fromEntries(new URLSearchParams(body));
    if (opts.twilioToken) {
      const full = (opts.publicUrl ? opts.publicUrl.replace(/\/$/, '') : lanUrl()) + url.pathname + url.search;
      if (!safeEqual(req.headers['x-twilio-signature'] || '', twilioSignature(opts.twilioToken, full, params))) { res.writeHead(403); return res.end(); }
    }
    const r = texts.submit({ text: params.Body || '', source: 'sms', sender: 'sms:' + (params.From || '') });
    const reply = r.ok ? 'Got it! Watch the screen.' : `Not shown: ${r.reason}.`;
    res.writeHead(200, { 'content-type': 'text/xml' });
    res.end(`<?xml version="1.0" encoding="UTF-8"?><Response><Message>${reply.replace(/[<>&]/g, '')}</Message></Response>`);
  }

  let server;
  if (opts.https) {
    const dir = path.join(__dirname, 'certs');
    server = https.createServer({ key: fs.readFileSync(path.join(dir, 'key.pem')), cert: fs.readFileSync(path.join(dir, 'cert.pem')) }, handle);
  } else {
    server = http.createServer(handle);
  }

  // ---------- WebSocket ----------
  const wss = new WebSocketServer({ server, path: '/ws', maxPayload: 64 * 1024 });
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
    send(ws, { type: 'hello', id, mode: show.mode, venue: show.venue, version: VERSION, modes: MODES, epoch, now: opts.now(), signups: opts.signups });
    if (role === 'phone') lights.attach(ws, url.searchParams);
    if (role === 'screen') send(ws, { type: 'cue', cue: lights.cue, prev: lights.prevCue });
    if (role === 'control') sendControlStatus(ws);

    ws.on('pong', () => { ws.isAlive = true; });
    ws.on('message', (data) => {
      if (--ws.budget < 0) return; // rate limit: ~60 messages per second
      if (role === 'phone' && data.length > 2048) return;
      let msg;
      try { msg = JSON.parse(data); } catch { return; }
      if (!msg || typeof msg.type !== 'string') return;
      if (role === 'phone') {
        // A phone held up as a light sends nothing but clock pings: that still counts as being here.
        const here = crowd.clients.get(id);
        if (here) here.lastSeen = opts.now(); else crowd.join(id, opts.now());
        if (lights.onPhone(ws, msg)) return;
        if (msg.type === 'text') { const r = texts.submit({ text: msg.text, source: 'phone', sender: id }); send(ws, { type: 'textAck', ok: r.ok, status: r.status, reason: r.reason || null }); return; }
        crowd.input(id, msg, opts.now());
      } else if (role === 'control') onControl(msg, ws);
      else if (role === 'screen' && msg.type === 'clock' && Number.isFinite(msg.c)) send(ws, { type: 'clock', c: msg.c, s: opts.now() });
    });
    ws.on('close', () => {
      sockets[role].delete(ws);
      if (role === 'phone') { crowd.leave(id); lights.dropPhone(ws); }
    });
  });

  function sendControlStatus(ws) {
    const o = { type: 'status', lights: lights.snapshot(), input: lightIn.status(), texts: texts.snapshot(), signups: opts.signups, epoch, now: opts.now() };
    if (ws) send(ws, o); else broadcast(['control'], o);
  }

  function onControl(msg, ws) {
    switch (msg.type) {
      case 'clock': if (Number.isFinite(msg.c)) send(ws, { type: 'clock', c: msg.c, s: opts.now() }); return;
      case 'cue': lights.setCue(msg.cue); break;
      case 'map': lights.startMapping(msg.frameMs); break;
      case 'mapResult': lights.applyMapping(msg.points); break;
      case 'golden': lights.pickGolden(msg.note); break;
      case 'vote': lights.startVote(msg.vote || {}); break;
      case 'voteEnd': lights.endVote(); break;
      case 'duets': lights.startDuets(msg.pairs); break;
      case 'duetsEnd': lights.endDuets(); break;
      case 'keepsake': lights.sendKeepsakes(msg.title, show.venue, opts.signups); break;
      case 'show': lights.playShow(msg.name); break;
      case 'showStop': lights.stopShow(); break;
      case 'textApprove': texts.approve(msg.id, msg.routes); break;
      case 'textReject': texts.reject(msg.id); break;
      case 'textResend': texts.resend(msg.id, msg.routes); break;
      case 'textMode': texts.setMode(msg.mode); break;
      case 'textRoutes': texts.setRoutes(msg.routes); break;
      case 'textSay': { // the operator types a message in themselves; it skips the review queue
        const r = texts.submit({ text: String(msg.text || ''), source: 'operator', sender: 'operator:' + Date.now() });
        if (r.status === 'queued' && r.msg) texts.approve(r.msg.id, msg.routes);
        break;
      }
      default: break;
    }
    if (msg.type !== 'clock') textsDirty = true; // refresh desks after any operator action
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
  let lastSign = null, lastRecord = 0, tickCount = 0, recStream = null;

  function tick() {
    const now = opts.now();
    const state = crowd.tick(now);
    state.mode = show.mode;
    tickCount++;
    lights.tickLog(state);
    if (lights.vote) {
      const votes = new Map();
      for (const ws of sockets.phone) if (ws.node.vote != null) votes.set(ws.id, ws.node.vote);
      for (const st of state.stars) if (votes.has(st.id)) st.v = votes.get(st.id);
    }
    if (lights.cue.fx === 'pixel' && tickCount % 2 === 0) state.grid = { cols: lightIn.grid.cols, rows: lightIn.grid.rows, px: Buffer.from(lightIn.grid.data).toString('base64') };
    broadcast(['screen'], { type: 'state', state });
    if (lights.vote) {
      if (now >= lights.vote.endsAt) lights.endVote();
      else if (tickCount % 4 === 0) broadcast(['screen', 'control'], { type: 'voteTally', counts: lights.tally() });
    }
    if (textsDirty && tickCount % 4 === 0) { textsDirty = false; sendControlStatus(); }
    else if (tickCount % 40 === 0) sendControlStatus();
    if (tickCount % 5 === 0) broadcast(['control'], { type: 'state', state: { count: state.count, energy: state.energy, bpm: state.bpm, chord: state.chord, constellations: state.constellations.length, mode: show.mode, currentSign: state.currentSign, grid: state.grid } });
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
      if (k.age < opts.tickMs * 1.5) for (const ws of sockets.phone) if (k.ids.includes(ws.id)) { send(ws, { type: 'constellation', name: k.name }); ws.node.stats.constellations.push(k.name); }
    }

    if (oscSock && tickCount % 2 === 0) {
      const msgs = [['/crowd/energy', state.energy], ['/crowd/count', state.count], ['/crowd/tilt/x', (state.tilt.x + 1) / 2], ['/crowd/tilt/y', (state.tilt.y + 1) / 2], ['/crowd/bpm', state.bpm / 200], ['/crowd/voices', Math.min(1, state.voices.length / 20)]];
      for (const [addr, v] of msgs) oscSend(addr, [v]);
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
    crowd, show, server, setMode, opts, lights, texts, lightIn,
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
          console.log(`  Light desk:    ${base}/lights?key=${opts.controlKey}`);
          console.log(`  Texts desk:    ${base}/texts?key=${opts.controlKey}`);
          console.log(`  Section QRs:   ${base}/sections?key=${opts.controlKey}`);
          console.log(`  Stage camera:  ${base}/mapper?key=${opts.controlKey}`);
          console.log(`  PA timecode:   ${base}/beacon?key=${opts.controlKey}`);
          console.log(`  SMS webhook:   ${base}/sms${opts.twilioToken ? ' (Twilio signatures checked)' : ' (set TWILIO_AUTH_TOKEN to check signatures)'}`);
          if (opts.artnet || opts.sacn) console.log(`  Light input:   ${opts.artnet ? `Art-Net universe ${opts.artnetUniverse}` : ''}${opts.artnet && opts.sacn ? ', ' : ''}${opts.sacn ? `sACN universe ${opts.sacnUniverse}` : ''} → ${lightIn.grid.cols}×${lightIn.grid.rows} crowd pixels (${lightIn.grid.universes} universe${lightIn.grid.universes > 1 ? 's' : ''})`);
          if (oscSock) console.log(`  OSC out:       ${oscHost}:${oscPort}`);
          if (!opts.https && !opts.publicUrl) console.log('  Note: phones need HTTPS for the mic, camera and tilt. Tapping works over plain HTTP. See README.');
        }
        resolve(this);
      }));
    },
    close() {
      clearInterval(tickTimer); clearInterval(pingTimer);
      lights.stopShow();
      lightIn.close();
      for (const res of sse) res.end();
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
