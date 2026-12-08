'use strict';
const test = require('node:test');
const assert = require('node:assert');
const dgram = require('dgram');
const { parseArtnet, parseSacn, DmxReceiver, buildArtPollReply } = require('../main/dmx');
const { artDmx, sacn } = require('../tools/send-test-dmx');

test('parses an Art-Net DMX packet', () => {
  const data = new Uint8Array(512);
  data[0] = 10; data[511] = 255;
  const p = parseArtnet(artDmx(0x0103, 7, data));
  assert.equal(p.type, 'dmx');
  assert.equal(p.portAddress, 0x0103);
  assert.equal(p.sequence, 7);
  assert.equal(p.data.length, 512);
  assert.equal(p.data[0], 10);
  assert.equal(p.data[511], 255);
});

test('ignores packets that are not Art-Net', () => {
  assert.equal(parseArtnet(Buffer.from('hello world, not art-net')), null);
});

test('parses an sACN data packet', () => {
  const data = new Uint8Array(512);
  data[0] = 42; data[100] = 200;
  const p = parseSacn(sacn(5, 3, data, 150));
  assert.equal(p.type, 'dmx');
  assert.equal(p.universe, 5);
  assert.equal(p.priority, 150);
  assert.equal(p.startCode, 0);
  assert.equal(p.data.length, 512);
  assert.equal(p.data[0], 42);
  assert.equal(p.data[100], 200);
  assert.equal(p.sourceName, 'twin-wave test sender');
});

test('ArtPollReply is 239 bytes and well formed', () => {
  const b = buildArtPollReply({ ip: '192.168.1.20', mac: 'aa:bb:cc:dd:ee:ff', shortName: 'Test', longName: 'Test node', portAddresses: [0, 1], bindIndex: 1 });
  assert.equal(b.length, 239);
  assert.equal(b.subarray(0, 8).toString('ascii'), 'Art-Net\0');
  assert.equal(b.readUInt16LE(8), 0x2100);
  assert.deepEqual([...b.subarray(10, 14)], [192, 168, 1, 20]);
  assert.equal(b.readUInt16BE(172), 2);
});

function waitFor(fn, ms = 2000) {
  return new Promise((resolve, reject) => {
    const t0 = Date.now();
    const iv = setInterval(() => {
      const v = fn();
      if (v) { clearInterval(iv); resolve(v); } else if (Date.now() - t0 > ms) { clearInterval(iv); reject(new Error('timed out')); }
    }, 10);
  });
}

test('receives Art-Net over UDP and maps Art-Net 0 to universe 1', async () => {
  const rx = new DmxReceiver();
  await rx.start({ artnet: true, sacn: false, artnetOffset: 1 });
  assert.ok(rx.artnetSock, `Art-Net socket did not open: ${rx.errors.join(', ')}`);
  const tx = dgram.createSocket('udp4');
  const data = new Uint8Array(512);
  data[0] = 99; data[13] = 77;
  const send = () => tx.send(artDmx(0, 1, data), 6454, '127.0.0.1');
  const iv = setInterval(send, 20);
  const got = await waitFor(() => rx.takeDirty()[1]).finally(() => clearInterval(iv));
  assert.equal(got[0], 99);
  assert.equal(got[13], 77);
  const st = rx.status();
  assert.equal(st.universes[0].protocol, 'Art-Net');
  tx.close();
  await rx.stop();
});

test('receives sACN over multicast and keeps the highest priority source', async (t) => {
  const rx = new DmxReceiver();
  await rx.start({ artnet: false, sacn: true, sacnUniverses: [3] });
  if (!rx.joined.has(3)) { t.skip(`multicast not available here: ${rx.errors.join(', ')}`); await rx.stop(); return; }
  const tx = dgram.createSocket('udp4');
  await new Promise((r) => tx.bind(r));
  try { tx.setMulticastLoopback(true); } catch {}
  const low = new Uint8Array(512); low[0] = 10;
  const high = new Uint8Array(512); high[0] = 220;
  const lowPkt = sacn(3, 1, low, 50);
  // a second source: different CID, higher priority
  const highPkt = Buffer.from(sacn(3, 1, high, 180));
  highPkt[22] ^= 0xff;
  const iv = setInterval(() => {
    tx.send(lowPkt, 5568, '239.255.0.3');
    tx.send(highPkt, 5568, '239.255.0.3');
  }, 20);
  let got = null;
  try {
    got = await waitFor(() => { const d = rx.takeDirty()[3]; return d && d[0] === 220 ? d : null; }, 3000);
  } catch {
    // some sandboxes drop multicast loopback: fall back to unicast to the bound port
    const iv2 = setInterval(() => { tx.send(lowPkt, 5568, '127.0.0.1'); tx.send(highPkt, 5568, '127.0.0.1'); }, 20);
    got = await waitFor(() => { const d = rx.takeDirty()[3]; return d && d[0] === 220 ? d : null; }, 3000).finally(() => clearInterval(iv2));
  } finally { clearInterval(iv); }
  assert.equal(got[0], 220);
  tx.close();
  await rx.stop();
});
