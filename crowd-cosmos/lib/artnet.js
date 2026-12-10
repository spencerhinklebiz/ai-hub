// Receive lighting data from a desk (Lightkey, or anything that speaks Art-Net or sACN) and treat the
// crowd as one big RGB pixel fixture: `cols` × `rows` pixels, 3 channels each, 170 pixels per universe.
const dgram = require('dgram');
const os = require('os');
const { EventEmitter } = require('events');

const ARTNET_PORT = 6454, SACN_PORT = 5568;
const ID = Buffer.from('Art-Net\0', 'latin1');
const ACN_ID = Buffer.from([0x41, 0x53, 0x43, 0x2d, 0x45, 0x31, 0x2e, 0x31, 0x37, 0x00, 0x00, 0x00]);

function parseArtNet(buf) {
  if (buf.length < 10 || !buf.subarray(0, 8).equals(ID)) return null;
  const op = buf.readUInt16LE(8);
  if (op === 0x5000) { // ArtDmx
    if (buf.length < 18) return null;
    const universe = ((buf[15] & 0x7f) << 8) | buf[14];
    const len = Math.min(buf.readUInt16BE(16), buf.length - 18);
    return { op: 'dmx', universe, data: buf.subarray(18, 18 + len) };
  }
  if (op === 0x2000) return { op: 'poll' };
  return { op: 'other', code: op };
}

function parseSacn(buf) {
  if (buf.length < 126 || !buf.subarray(4, 16).equals(ACN_ID)) return null;
  if (buf.readUInt32BE(18) !== 4 || buf.readUInt32BE(40) !== 2 || buf[117] !== 2) return null;
  const universe = buf.readUInt16BE(113);
  const count = buf.readUInt16BE(123); // includes the start code
  if (buf[125] !== 0) return null; // only plain DMX data (start code 0)
  return { op: 'dmx', universe, data: buf.subarray(126, Math.min(buf.length, 125 + count)) };
}

// Builds a minimal ArtPollReply so the desk can find this node on the network.
function pollReply(ip, opts) {
  const b = Buffer.alloc(239);
  ID.copy(b, 0);
  b.writeUInt16LE(0x2100, 8);
  ip.split('.').forEach((v, i) => { b[10 + i] = +v; });
  b.writeUInt16LE(ARTNET_PORT, 14);
  b[16] = 0; b[17] = 1; // firmware version
  b[18] = (opts.universe >> 8) & 0x7f; // Net
  b[19] = (opts.universe >> 4) & 0x0f; // Sub-Net
  b[23] = 0xd0; // status: indicators normal, addresses set from the network
  b.write((opts.shortName || 'Crowd Cosmos').slice(0, 17), 26, 'latin1');
  b.write((opts.longName || 'Crowd x Cosmos phone pixels').slice(0, 63), 44, 'latin1');
  b.write('#0001 [0000] OK', 108, 'latin1');
  const ports = Math.min(4, opts.universes || 1);
  b[173] = ports;
  for (let i = 0; i < ports; i++) {
    b[174 + i] = 0x80; // this port outputs DMX from the network
    b[182 + i] = 0x80; // data is being output
    b[190 + i] = (opts.universe + i) & 0x0f; // SwOut
  }
  b[200] = 0x00; // style: a node
  return b;
}

class PixelGrid {
  constructor(cols, rows) {
    this.cols = cols; this.rows = rows;
    this.data = new Uint8Array(cols * rows * 3);
    this.updatedAt = 0;
  }
  get universes() { return Math.ceil((this.cols * this.rows) / 170); }
  // part: which universe of the fixture (0 = first), data: its DMX channels
  write(part, data, now) {
    const start = part * 170 * 3;
    const n = Math.min(data.length - (data.length % 3), this.data.length - start, 510);
    if (n <= 0) return;
    this.data.set(data.subarray(0, n), start);
    this.updatedAt = now;
  }
  // Pixels are laid out row by row from the front-left of the room (as Lightkey's matrix would be patched).
  at(x, y) {
    const c = Math.min(this.cols - 1, Math.max(0, Math.floor(x * this.cols)));
    const r = Math.min(this.rows - 1, Math.max(0, Math.floor(y * this.rows)));
    const i = (r * this.cols + c) * 3;
    return [this.data[i], this.data[i + 1], this.data[i + 2]];
  }
}

class LightInput extends EventEmitter {
  constructor(opts) {
    super();
    this.opts = Object.assign({ artnet: true, sacn: false, universe: 0, sacnUniverse: 1, cols: 16, rows: 9, bind: '0.0.0.0', artnetPort: ARTNET_PORT, sacnPort: SACN_PORT }, opts || {});
    this.grid = new PixelGrid(this.opts.cols, this.opts.rows);
    this.sockets = [];
    this.packets = 0;
    this.lastSource = null;
  }
  start() {
    const o = this.opts;
    if (o.artnet) {
      const s = dgram.createSocket({ type: 'udp4', reuseAddr: true });
      s.on('message', (buf, rinfo) => this.onArtNet(buf, rinfo, s));
      s.on('error', (e) => this.emit('error', e));
      s.bind(o.artnetPort, o.bind, () => { try { s.setBroadcast(true); } catch (e) { /* ignore */ } });
      this.sockets.push(s);
    }
    if (o.sacn) {
      const s = dgram.createSocket({ type: 'udp4', reuseAddr: true });
      s.on('message', (buf, rinfo) => this.onSacn(buf, rinfo));
      s.on('error', (e) => this.emit('error', e));
      s.bind(o.sacnPort, o.bind, () => {
        for (let u = 0; u < this.grid.universes; u++) {
          const uni = o.sacnUniverse + u;
          try { s.addMembership(`239.255.${(uni >> 8) & 255}.${uni & 255}`); } catch (e) { /* unicast still works */ }
        }
      });
      this.sockets.push(s);
    }
    return this;
  }
  onArtNet(buf, rinfo, sock) {
    const p = parseArtNet(buf);
    if (!p) return;
    if (p.op === 'poll') {
      const reply = pollReply(localIp(), { universe: this.opts.universe, universes: this.grid.universes });
      sock.send(reply, ARTNET_PORT, rinfo.address);
      return;
    }
    if (p.op === 'dmx') this.take(p.universe - this.opts.universe, p.data, `Art-Net from ${rinfo.address}`);
  }
  onSacn(buf, rinfo) {
    const p = parseSacn(buf);
    if (p) this.take(p.universe - this.opts.sacnUniverse, p.data, `sACN from ${rinfo.address}`);
  }
  take(part, data, source) {
    if (part < 0 || part >= this.grid.universes) return;
    this.grid.write(part, data, Date.now());
    this.packets++;
    this.lastSource = source;
    this.emit('frame', this.grid);
  }
  status() {
    return { packets: this.packets, source: this.lastSource, live: Date.now() - this.grid.updatedAt < 2000, cols: this.grid.cols, rows: this.grid.rows, universe: this.opts.universe, universes: this.grid.universes, sacn: this.opts.sacn, sacnUniverse: this.opts.sacnUniverse };
  }
  close() { for (const s of this.sockets) try { s.close(); } catch (e) { /* ignore */ } this.sockets = []; }
}

function localIp() {
  for (const list of Object.values(os.networkInterfaces())) for (const a of list || []) if (a.family === 'IPv4' && !a.internal) return a.address;
  return '127.0.0.1';
}

// For tests and the rehearsal tools: build the packets a desk would send.
function artDmxPacket(universe, data, seq) {
  const b = Buffer.alloc(18 + data.length);
  ID.copy(b, 0);
  b.writeUInt16LE(0x5000, 8);
  b[10] = 0; b[11] = 14; b[12] = seq || 0; b[13] = 0;
  b[14] = universe & 0xff; b[15] = (universe >> 8) & 0x7f;
  b.writeUInt16BE(data.length, 16);
  Buffer.from(data).copy(b, 18);
  return b;
}
function sacnPacket(universe, data) {
  const b = Buffer.alloc(126 + data.length);
  b.writeUInt16BE(0x0010, 0); b.writeUInt16BE(0, 2); ACN_ID.copy(b, 4);
  b.writeUInt16BE(0x7000 | (b.length - 16), 16); b.writeUInt32BE(4, 18);
  b.writeUInt16BE(0x7000 | (b.length - 38), 38); b.writeUInt32BE(2, 40);
  b.write('test', 44, 'latin1'); b[108] = 100; b.writeUInt16BE(universe, 113);
  b.writeUInt16BE(0x7000 | (b.length - 115), 115); b[117] = 2; b[118] = 0xa1;
  b.writeUInt16BE(0, 119); b.writeUInt16BE(1, 121); b.writeUInt16BE(data.length + 1, 123); b[125] = 0;
  Buffer.from(data).copy(b, 126);
  return b;
}

module.exports = { LightInput, PixelGrid, parseArtNet, parseSacn, pollReply, artDmxPacket, sacnPacket, ARTNET_PORT, SACN_PORT };
