'use strict';

// The phone link: a small web server on the local Wi-Fi that a phone reaches by scanning a QR code.
//
//   GET  /              the phone page (renderer/phone/index.html)
//   GET  /stage.usdz    the stage as it looks right now, for Apple's AR Quick Look (made on request);
//                       ?look=<id> freezes one of the built-in looks instead
//   GET  /frame.jpg     the newest live picture (waits briefly for one newer than ?after=)
//   POST /pose          where the phone looks and stands, for the live picture
//   GET  /info          the stage name and whether the live picture is running
//
// It runs on plain HTTP (port 8642) and, for turning-the-phone-to-look (Safari only gives motion
// to secure pages), also on HTTPS (port 8643) with a certificate made on this computer. Safari warns
// once about that certificate. Nothing leaves the local network.

const http = require('http');
const https = require('https');
const os = require('os');
const fs = require('fs');
const path = require('path');

const HTTP_PORT = 8642;
const HTTPS_PORT = 8643;
const PAGE_DIR = path.join(__dirname, '..', 'renderer', 'phone');

function lanAddress() {
  const nets = os.networkInterfaces();
  const all = [];
  for (const [name, list] of Object.entries(nets)) {
    for (const n of list || []) {
      if (n.family === 'IPv4' && !n.internal) all.push({ name, address: n.address });
    }
  }
  // Wi-Fi first on a Mac (en0), then any private address
  const pick = all.find((n) => n.name === 'en0') || all.find((n) => /^(192\.168|10\.|172\.(1[6-9]|2\d|3[01]))/.test(n.address)) || all[0];
  return pick ? pick.address : null;
}

class PhoneServer {
  constructor({ userData, getWindow }) {
    this.userData = userData;
    this.getWindow = getWindow;
    this.servers = [];
    this.frame = null;       // { seq, data }
    this.waiters = [];       // long-polls waiting for a newer frame
    this.lastFrameAsk = 0;
    this.liveOn = false;
    this.exports = new Map();
    this.exportSeq = 0;
    this.info = { title: '', version: '' };
    this.error = null;
    this.https = false;
    this.lastExport = null;
  }

  status() {
    const ip = lanAddress();
    return {
      on: this.servers.length > 0,
      ip,
      url: ip && this.servers.length ? `http://${ip}:${HTTP_PORT}/` : null,
      secureUrl: ip && this.https ? `https://${ip}:${HTTPS_PORT}/?live=1` : null,
      live: this.liveOn,
      error: this.error,
      lastExport: this.lastExport,
    };
  }

  async start() {
    if (this.servers.length) return this.status();
    this.error = null;
    const handler = (req, res) => this._handle(req, res).catch((e) => {
      try { res.writeHead(500, { 'Content-Type': 'text/plain' }); res.end(String(e.message || e)); } catch {}
    });
    try {
      const s = http.createServer(handler);
      await new Promise((resolve, reject) => { s.once('error', reject); s.listen(HTTP_PORT, '0.0.0.0', resolve); });
      this.servers.push(s);
    } catch (e) {
      this.error = e.code === 'EADDRINUSE' ? `Port ${HTTP_PORT} is in use by another program.` : e.message;
      return this.status();
    }
    try {
      const { key, cert } = await this._certificate();
      const s = https.createServer({ key, cert }, handler);
      await new Promise((resolve, reject) => { s.once('error', reject); s.listen(HTTPS_PORT, '0.0.0.0', resolve); });
      this.servers.push(s);
      this.https = true;
    } catch (e) {
      this.https = false; // the plain page still works; only motion look needs this
      console.warn('phone https:', e.message);
    }
    this._liveTimer = setInterval(() => this._checkLive(), 500);
    this._notify();
    return this.status();
  }

  stop() {
    for (const s of this.servers) try { s.close(); s.closeAllConnections?.(); } catch {}
    this.servers = [];
    this.https = false;
    clearInterval(this._liveTimer);
    this._setLive(false);
    for (const w of this.waiters) try { w.res.writeHead(204); w.res.end(); } catch {}
    this.waiters = [];
    this._notify();
    return this.status();
  }

  // a certificate for this computer, made once and kept with the settings
  async _certificate() {
    const file = path.join(this.userData, 'phone-cert.json');
    try {
      const c = JSON.parse(fs.readFileSync(file, 'utf8'));
      if (c.key && c.cert && c.ip === lanAddress()) return c;
    } catch {}
    const selfsigned = require('selfsigned');
    const ip = lanAddress() || '127.0.0.1';
    const r = await selfsigned.generate([{ name: 'commonName', value: 'Twin Wave Previz' }], {
      days: 3650, keySize: 2048,
      extensions: [{ name: 'subjectAltName', altNames: [{ type: 7, ip }, { type: 2, value: 'localhost' }] }],
    });
    const c = { key: r.private, cert: r.cert, ip };
    try { fs.writeFileSync(file, JSON.stringify(c)); } catch {}
    return c;
  }

  // ---- from the window
  setInfo(info) { this.info = { ...this.info, ...info }; }

  pushFrame(data) {
    this.frame = { seq: (this.frame?.seq || 0) + 1, data: Buffer.from(data) };
    const ws = this.waiters;
    this.waiters = [];
    for (const w of ws) this._sendFrame(w.res);
  }

  exportDone({ id, data, error, stats }) {
    const p = this.exports.get(id);
    if (!p) return;
    this.exports.delete(id);
    clearTimeout(p.timer);
    if (error) p.reject(new Error(error));
    else {
      this.lastExport = { at: Date.now(), bytes: data.byteLength, stats };
      this._notify();
      p.resolve(Buffer.from(data));
    }
  }

  _askExport(look = null) {
    const win = this.getWindow();
    if (!win) return Promise.reject(new Error('The previz window is closed.'));
    const id = ++this.exportSeq;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => { this.exports.delete(id); reject(new Error('The previz took too long to make the AR file.')); }, 90000);
      this.exports.set(id, { resolve, reject, timer });
      win.webContents.send('phone-export', id, look);
    });
  }

  _send(channel, payload) {
    const win = this.getWindow();
    if (win && !win.isDestroyed()) win.webContents.send(channel, payload);
  }

  _notify() { this._send('phone-status', this.status()); }

  _setLive(on) {
    if (this.liveOn === on) return;
    this.liveOn = on;
    this._send('phone-live', on);
    this._notify();
  }

  _checkLive() { this._setLive(Date.now() - this.lastFrameAsk < 2500); }

  _sendFrame(res) {
    const f = this.frame;
    if (!f) { res.writeHead(204, { 'Cache-Control': 'no-store' }); res.end(); return; }
    res.writeHead(200, { 'Content-Type': 'image/jpeg', 'Content-Length': f.data.length, 'Cache-Control': 'no-store', 'X-Seq': String(f.seq), 'Access-Control-Expose-Headers': 'X-Seq' });
    res.end(f.data);
  }

  async _handle(req, res) {
    const url = new URL(req.url, 'http://x');
    const p = url.pathname;
    if (req.method === 'GET' && (p === '/' || p === '/index.html')) {
      const html = fs.readFileSync(path.join(PAGE_DIR, 'index.html'));
      res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' });
      res.end(html);
      return;
    }
    if (req.method === 'GET' && p === '/ar.svg') {
      res.writeHead(200, { 'Content-Type': 'image/svg+xml', 'Cache-Control': 'max-age=3600' });
      res.end(fs.readFileSync(path.join(PAGE_DIR, 'ar.svg')));
      return;
    }
    if (req.method === 'GET' && p === '/info') {
      res.writeHead(200, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' });
      res.end(JSON.stringify({ ...this.info, live: this.liveOn, secureUrl: this.status().secureUrl }));
      return;
    }
    if (req.method === 'GET' && p === '/stage.usdz') {
      const look = (url.searchParams.get('look') || '').replace(/[^\w-]/g, '').slice(0, 32) || null;
      const data = await this._askExport(look);
      res.writeHead(200, {
        'Content-Type': 'model/vnd.usdz+zip', 'Content-Length': data.length, 'Cache-Control': 'no-store',
        'Content-Disposition': `inline; filename="${(this.info.key || 'stage').replace(/[^\w-]/g, '_')}.usdz"`,
      });
      res.end(data);
      return;
    }
    if (req.method === 'GET' && p === '/frame.jpg') {
      this.lastFrameAsk = Date.now();
      this._setLive(true);
      const after = +url.searchParams.get('after') || 0;
      if (this.frame && this.frame.seq > after) { this._sendFrame(res); return; }
      const w = { res };
      this.waiters.push(w);
      setTimeout(() => {
        const i = this.waiters.indexOf(w);
        if (i >= 0) { this.waiters.splice(i, 1); this._sendFrame(res); }
      }, 600);
      return;
    }
    if (req.method === 'POST' && p === '/pose') {
      let body = '';
      req.on('data', (c) => { body += c; if (body.length > 4096) req.destroy(); });
      await new Promise((r) => req.on('end', r));
      try { this._send('phone-pose', JSON.parse(body)); } catch {}
      res.writeHead(204);
      res.end();
      return;
    }
    res.writeHead(404, { 'Content-Type': 'text/plain' });
    res.end('Not found');
  }
}

module.exports = { PhoneServer, lanAddress, HTTP_PORT, HTTPS_PORT };
