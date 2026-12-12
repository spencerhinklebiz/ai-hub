// Art-Net and sACN (E1.31) receiver. Pure Node (dgram), no dependencies.
//
// Universe numbering inside the app is the "show universe", 1-based, the way
// Lightkey and most consoles show it.
//   sACN universe N        -> show universe N
//   Art-Net port-address P -> show universe P + artnetOffset (default 1, so Art-Net 0 = universe 1)
// Whether Lightkey numbers Art-Net from 0 or 1 is NOT verified: the offset is a setting.

'use strict';

const dgram = require('dgram');
const os = require('os');
const { EventEmitter } = require('events');

const ARTNET_PORT = 6454;
const SACN_PORT = 5568;
const ARTNET_ID = Buffer.from('Art-Net\0', 'ascii');
const ACN_ID = Buffer.from('ASC-E1.17\0\0\0', 'ascii');
const OP_POLL = 0x2000;
const OP_POLL_REPLY = 0x2100;
const OP_DMX = 0x5000;
const SACN_SOURCE_TIMEOUT_MS = 2500;

// ---------- parsers (exported for tests) ----------

function parseArtnet(buf) {
  if (buf.length < 10 || !buf.subarray(0, 8).equals(ARTNET_ID)) return null;
  const op = buf.readUInt16LE(8);
  if (op === OP_POLL) return { type: 'poll' };
  if (op !== OP_DMX) return { type: 'other', op };
  if (buf.length < 18) return null;
  const sequence = buf[12];
  const portAddress = ((buf[15] & 0x7f) << 8) | buf[14];
  const length = Math.min(buf.readUInt16BE(16), 512, buf.length - 18);
  return { type: 'dmx', sequence, portAddress, data: buf.subarray(18, 18 + length) };
}

function parseSacn(buf) {
  if (buf.length < 126) return null;
  if (!buf.subarray(4, 16).equals(ACN_ID)) return null;
  const rootVector = buf.readUInt32BE(18);
  if (rootVector !== 0x00000004) return { type: 'other' }; // 0x08 = extended (sync / discovery)
  const framingVector = buf.readUInt32BE(40);
  if (framingVector !== 0x00000002) return { type: 'other' };
  const cid = buf.subarray(22, 38).toString('hex');
  const sourceName = buf.subarray(44, 108).toString('utf8').replace(/\0.*$/s, '');
  const priority = buf[108];
  const sequence = buf[111];
  const options = buf[112];
  const universe = buf.readUInt16BE(113);
  const propCount = buf.readUInt16BE(123);
  const startCode = buf[125];
  const length = Math.max(0, Math.min(propCount - 1, 512, buf.length - 126));
  return {
    type: 'dmx',
    cid,
    sourceName,
    priority,
    sequence,
    preview: (options & 0x80) !== 0,
    terminated: (options & 0x40) !== 0,
    universe,
    startCode,
    data: buf.subarray(126, 126 + length),
  };
}

function sacnMulticastAddress(universe) {
  return `239.255.${(universe >> 8) & 0xff}.${universe & 0xff}`;
}

function localIPv4s() {
  const out = [];
  for (const list of Object.values(os.networkInterfaces())) {
    for (const ni of list || []) if (ni.family === 'IPv4' && !ni.internal) out.push(ni);
  }
  return out;
}

function buildArtPollReply({ ip, mac, shortName, longName, portAddresses, bindIndex }) {
  const b = Buffer.alloc(239);
  ARTNET_ID.copy(b, 0);
  b.writeUInt16LE(OP_POLL_REPLY, 8);
  ip.split('.').forEach((n, i) => (b[10 + i] = Number(n) & 0xff));
  b.writeUInt16LE(ARTNET_PORT, 14);
  b.writeUInt16BE(1, 16); // firmware version
  const first = portAddresses[0] || 0;
  b[18] = (first >> 8) & 0x7f; // NetSwitch
  b[19] = (first >> 4) & 0x0f; // SubSwitch
  b.writeUInt16BE(0x00ff, 20); // OEM: unknown
  b[23] = 0xd0; // Status1: indicators normal, port-address set by front panel
  b.write(shortName.slice(0, 17), 26, 'ascii');
  b.write(longName.slice(0, 63), 44, 'ascii');
  b.write('#0001 [0000] Twin Wave Previz listening', 108, 'ascii');
  const ports = portAddresses.slice(0, 4);
  b.writeUInt16BE(ports.length, 172);
  ports.forEach((pa, i) => {
    b[174 + i] = 0x80; // can output DMX512 from Art-Net
    b[182 + i] = 0x80; // data is being transmitted (good output)
    b[190 + i] = pa & 0x0f; // SwOut
  });
  b[200] = 0x00; // StNode
  (mac || '00:00:00:00:00:00').split(':').forEach((h, i) => (b[201 + i] = parseInt(h, 16) || 0));
  ip.split('.').forEach((n, i) => (b[207 + i] = Number(n) & 0xff));
  b[211] = bindIndex;
  b[212] = 0x08; // Status2: supports 15-bit port-address
  return b;
}

// ---------- receiver ----------

class DmxReceiver extends EventEmitter {
  constructor() {
    super();
    this.config = { artnet: true, sacn: true, artnetOffset: 1, sacnUniverses: [1, 2, 3, 4] };
    this.universes = new Map(); // showUniverse -> { data: Uint8Array(512), dirty, protocol, source, packets, lastAt }
    this.sacnSources = new Map(); // universe -> Map(cid -> { priority, lastAt, data, name, ip })
    this.artnetSock = null;
    this.sacnSock = null;
    this.joined = new Set();
    this.errors = [];
  }

  async start(config) {
    if (config) Object.assign(this.config, config);
    await this.stop();
    this.errors = [];
    if (this.config.artnet) await this._startArtnet();
    if (this.config.sacn) await this._startSacn();
  }

  async stop() {
    for (const s of [this.artnetSock, this.sacnSock]) if (s) try { s.close(); } catch {}
    this.artnetSock = this.sacnSock = null;
    this.joined.clear();
  }

  _bind(sock, port) {
    return new Promise((resolve) => {
      sock.once('error', (e) => { this.errors.push(`${port}: ${e.message}`); resolve(false); });
      sock.bind(port, () => resolve(true));
    });
  }

  async _startArtnet() {
    const sock = dgram.createSocket({ type: 'udp4', reuseAddr: true });
    if (!(await this._bind(sock, ARTNET_PORT))) return;
    try { sock.setBroadcast(true); } catch {}
    sock.on('error', (e) => this.errors.push(`Art-Net: ${e.message}`));
    sock.on('message', (msg, rinfo) => this._onArtnet(msg, rinfo));
    this.artnetSock = sock;
  }

  async _startSacn() {
    const sock = dgram.createSocket({ type: 'udp4', reuseAddr: true });
    if (!(await this._bind(sock, SACN_PORT))) return;
    sock.on('error', (e) => this.errors.push(`sACN: ${e.message}`));
    sock.on('message', (msg, rinfo) => this._onSacn(msg, rinfo));
    this.sacnSock = sock;
    this.joinSacnUniverses(this.config.sacnUniverses);
  }

  joinSacnUniverses(list) {
    this.config.sacnUniverses = [...new Set(list)].filter((u) => u >= 1 && u <= 63999);
    if (!this.sacnSock) return;
    const ifaces = localIPv4s();
    for (const u of this.config.sacnUniverses) {
      if (this.joined.has(u)) continue;
      const group = sacnMulticastAddress(u);
      let ok = false;
      for (const ni of ifaces.length ? ifaces : [{ address: undefined }]) {
        try { this.sacnSock.addMembership(group, ni.address); ok = true; } catch {}
      }
      if (ok) this.joined.add(u); else this.errors.push(`sACN: could not join ${group}`);
    }
  }

  _universe(u) {
    let e = this.universes.get(u);
    if (!e) {
      e = { data: new Uint8Array(512), dirty: true, protocol: '', source: '', packets: 0, lastAt: 0 };
      this.universes.set(u, e);
    }
    return e;
  }

  _onArtnet(msg, rinfo) {
    const p = parseArtnet(msg);
    if (!p) return;
    if (p.type === 'poll') return this._replyPoll(rinfo);
    if (p.type !== 'dmx') return;
    const u = p.portAddress + this.config.artnetOffset;
    const e = this._universe(u);
    e.data.fill(0);
    e.data.set(p.data);
    e.dirty = true;
    e.protocol = 'Art-Net';
    e.source = rinfo.address;
    e.packets++;
    e.lastAt = Date.now();
  }

  _onSacn(msg, rinfo) {
    const p = parseSacn(msg);
    if (!p || p.type !== 'dmx' || p.preview || p.startCode !== 0) return;
    let sources = this.sacnSources.get(p.universe);
    if (!sources) this.sacnSources.set(p.universe, (sources = new Map()));
    const now = Date.now();
    if (p.terminated) { sources.delete(p.cid); return; }
    sources.set(p.cid, { priority: p.priority, lastAt: now, data: Buffer.from(p.data), name: p.sourceName, ip: rinfo.address });
    // highest priority live source wins
    let best = null;
    for (const [cid, s] of sources) {
      if (now - s.lastAt > SACN_SOURCE_TIMEOUT_MS) { sources.delete(cid); continue; }
      if (!best || s.priority > best.priority) best = s;
    }
    if (!best) return;
    const e = this._universe(p.universe);
    e.data.fill(0);
    e.data.set(best.data);
    e.dirty = true;
    e.protocol = 'sACN';
    e.source = `${best.name || 'sACN'} (${best.ip})`;
    e.packets++;
    e.lastAt = now;
  }

  _replyPoll(rinfo) {
    if (!this.artnetSock) return;
    const patched = [...new Set(this.config.sacnUniverses)].map((u) => u - this.config.artnetOffset).filter((p) => p >= 0);
    const ports = patched.length ? patched : [0];
    for (const ni of localIPv4s()) {
      for (let i = 0; i < ports.length; i += 4) {
        const reply = buildArtPollReply({
          ip: ni.address, mac: ni.mac, shortName: 'TwinWavePreviz', longName: 'Twin Wave Previz (visualiser)',
          portAddresses: ports.slice(i, i + 4), bindIndex: i / 4 + 1,
        });
        this.artnetSock.send(reply, ARTNET_PORT, rinfo.address);
      }
    }
  }

  // Universes that changed since the last call: { [u]: Uint8Array }
  takeDirty() {
    const out = {};
    for (const [u, e] of this.universes) if (e.dirty) { out[u] = e.data.slice(); e.dirty = false; }
    return out;
  }

  status() {
    const now = Date.now();
    const universes = [...this.universes.entries()].sort((a, b) => a[0] - b[0]).map(([u, e]) => {
      const rate = e._lastPackets === undefined ? 0 : e.packets - e._lastPackets;
      e._lastPackets = e.packets;
      return { universe: u, protocol: e.protocol, source: e.source, rate, live: now - e.lastAt < 3000 };
    });
    return {
      artnet: !!this.artnetSock,
      sacn: !!this.sacnSock,
      sacnJoined: [...this.joined],
      artnetOffset: this.config.artnetOffset,
      addresses: localIPv4s().map((n) => n.address),
      universes,
      errors: this.errors.slice(-5),
    };
  }
}

module.exports = { DmxReceiver, parseArtnet, parseSacn, sacnMulticastAddress, buildArtPollReply, ARTNET_PORT, SACN_PORT };
