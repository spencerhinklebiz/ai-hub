// Sends test DMX to the previz without Lightkey: every fixture on, beams sweeping in unison.
// It uses the draft channel layouts from data/fixture-library.json and the app's default patch
// order, so it only lines up while the default auto-patch is in use.
//
// Usage: node tools/send-test-dmx.js [artnet|sacn] [host] [universe]
//   node tools/send-test-dmx.js sacn               (multicast, universe 1)
//   node tools/send-test-dmx.js artnet 127.0.0.1   (unicast Art-Net, universe 1 = Art-Net 0)
'use strict';
const dgram = require('dgram');

const proto = process.argv[2] || 'sacn';
const host = process.argv[3] || (proto === 'artnet' ? '255.255.255.255' : null);
const universe = Number(process.argv[4]) || 1;

function artDmx(portAddress, seq, data) {
  const b = Buffer.alloc(18 + 512);
  b.write('Art-Net\0', 0, 'ascii');
  b.writeUInt16LE(0x5000, 8);
  b.writeUInt16BE(14, 10);
  b[12] = seq; b[13] = 0;
  b[14] = portAddress & 0xff; b[15] = (portAddress >> 8) & 0x7f;
  b.writeUInt16BE(512, 16);
  Buffer.from(data).copy(b, 18);
  return b;
}

const CID = Buffer.from('7477707265766976697a746573742121', 'hex');
function sacn(universe, seq, data, priority = 100) {
  const b = Buffer.alloc(126 + 512);
  b.writeUInt16BE(0x0010, 0); b.writeUInt16BE(0, 2);
  b.write('ASC-E1.17\0\0\0', 4, 'ascii');
  b.writeUInt16BE(0x7000 | (638 - 16), 16);
  b.writeUInt32BE(0x00000004, 18);
  CID.copy(b, 22);
  b.writeUInt16BE(0x7000 | (638 - 38), 38);
  b.writeUInt32BE(0x00000002, 40);
  b.write('twin-wave test sender', 44, 'utf8');
  b[108] = priority;
  b.writeUInt16BE(0, 109);
  b[111] = seq; b[112] = 0;
  b.writeUInt16BE(universe, 113);
  b.writeUInt16BE(0x7000 | (638 - 115), 115);
  b[117] = 0x02; b[118] = 0xa1;
  b.writeUInt16BE(0, 119); b.writeUInt16BE(1, 121); b.writeUInt16BE(513, 123);
  b[125] = 0;
  Buffer.from(data).copy(b, 126);
  return b;
}

module.exports = { artDmx, sacn };

if (require.main === module) {
  const sock = dgram.createSocket('udp4');
  sock.bind(() => {
    sock.setBroadcast(true);
    let seq = 0;
    const t0 = Date.now();
    setInterval(() => {
      const t = (Date.now() - t0) / 1000;
      const d = new Uint8Array(512);
      // 8 beams x 14 ch from channel 1: pan, panF, tilt, tiltF, wheel, shutter, dimmer
      for (let i = 0; i < 8; i++) {
        const a = i * 14;
        const mirror = i % 2 ? -1 : 1;
        d[a] = 128 + Math.round(mirror * 20 * Math.sin(t * 0.4));
        d[a + 2] = 128 + Math.round(30 * Math.sin(t * 0.3));
        d[a + 4] = [0, 55, 95][Math.floor(t / 4) % 3];
        d[a + 5] = 255;
        d[a + 6] = 255;
      }
      // then everything else on, in a slow colour cycle (dimmer, r, g, b where the layouts start that way)
      for (let c = 8 * 14; c < 512; c++) {
        const k = c % 4;
        d[c] = k === 0 ? 255 : Math.round(127 + 127 * Math.sin(t * 0.5 + k * 2.1));
      }
      seq = (seq + 1) % 256;
      if (proto === 'artnet') sock.send(artDmx(universe - 1, seq, d), 6454, host);
      else sock.send(sacn(universe, seq, d), 5568, host || `239.255.${(universe >> 8) & 255}.${universe & 255}`);
    }, 25);
    console.log(`Sending ${proto} universe ${universe} to ${host || 'multicast'}. Ctrl+C to stop.`);
  });
}
