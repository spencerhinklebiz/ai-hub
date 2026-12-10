const test = require('node:test');
const assert = require('node:assert');
const dgram = require('dgram');
const WebSocket = require('ws');
const { createShow } = require('../server.js');
const osc = require('../lib/osc.js');
const fs = require('fs');
const os = require('os');
const path = require('path');

function open(url) {
  return new Promise((resolve, reject) => {
    const ws = new WebSocket(url);
    ws.inbox = [];
    ws.on('message', (d) => ws.inbox.push(JSON.parse(d)));
    ws.on('open', () => resolve(ws));
    ws.on('error', reject);
  });
}
function waitFor(ws, pred, ms) {
  return new Promise((resolve, reject) => {
    const t0 = Date.now();
    const iv = setInterval(() => {
      const hit = ws.inbox.find(pred);
      if (hit) { clearInterval(iv); resolve(hit); } else if (Date.now() - t0 > (ms || 2000)) { clearInterval(iv); reject(new Error('timeout')); }
    }, 10);
  });
}

test('phones, screen and control talk through the hub (with OSC out)', async () => {
  const udp = dgram.createSocket('udp4');
  const oscMsgs = [];
  udp.on('message', (m) => oscMsgs.push(osc.decode(m)));
  await new Promise((r) => udp.bind(0, '127.0.0.1', r));

  const show = createShow({ port: 0, host: '127.0.0.1', quiet: true, record: false, controlKey: 'k123', osc: `127.0.0.1:${udp.address().port}` });
  await show.listen();
  const base = `ws://127.0.0.1:${show.server.address().port}/ws`;
  try {
    const screen = await open(`${base}?role=screen`);
    const phones = await Promise.all(['aaaa1', 'bbbb2', 'cccc3'].map((id) => open(`${base}?role=phone&id=${id}`)));
    const hello = await waitFor(phones[0], (m) => m.type === 'hello');
    assert.strictEqual(hello.id, 'aaaa1');

    phones.forEach((p, i) => p.send(JSON.stringify({ type: 'pos', x: 0.5 + i * 0.03, y: 0.5 })));
    await new Promise((r) => setTimeout(r, 60));
    phones.forEach((p) => p.send(JSON.stringify({ type: 'tap' })));
    const st = await waitFor(screen, (m) => m.type === 'state' && m.state.constellations.length === 1);
    assert.strictEqual(st.state.count, 3);
    await waitFor(phones[1], (m) => m.type === 'constellation');

    // Control without the key is refused.
    const bad = new WebSocket(`${base}?role=control&key=nope`);
    const code = await new Promise((r) => bad.on('close', (c) => r(c)));
    assert.strictEqual(code, 4001);

    const control = await open(`${base}?role=control&key=k123`);
    phones[0].send(JSON.stringify({ type: 'birthday', month: 8, day: 10 }));
    control.send(JSON.stringify({ type: 'mode', mode: 'signs' }));
    await waitFor(phones[2], (m) => m.type === 'mode' && m.mode === 'signs');
    const flash = await waitFor(phones[0], (m) => m.type === 'sign' && m.yours === true, 3000);
    assert.strictEqual(flash.sign, 4); // Leo

    // Malformed input is ignored rather than crashing the hub.
    phones[1].send('not json');
    phones[1].send(JSON.stringify({ type: 'motion', x: 'NaN', shake: 99 }));
    await waitFor(screen, (m) => m.type === 'state' && m.state.mode === 'signs');

    await new Promise((r) => setTimeout(r, 250));
    const addrs = new Set(oscMsgs.map((m) => m.address));
    assert.ok(addrs.has('/crowd/energy') && addrs.has('/crowd/count'), [...addrs].join(','));
    const count = oscMsgs.filter((m) => m.address === '/crowd/count').pop();
    assert.strictEqual(count.args[0], 3);

    [screen, control, ...phones].forEach((w) => w.close());
  } finally {
    await show.close();
    udp.close();
  }
});

test('static pages and the info API are served, and path traversal is refused', async () => {
  const show = createShow({ port: 0, host: '127.0.0.1', quiet: true, record: false });
  await show.listen();
  const base = `http://127.0.0.1:${show.server.address().port}`;
  try {
    const info = await (await fetch(`${base}/api/info`)).json();
    assert.strictEqual(info.mode, 'crowd');
    assert.ok(info.modes.includes('chant'));
    for (const p of ['/', '/screen', '/control', '/replay', '/earth/', '/shared/astro.js', '/qr.svg']) {
      const r = await fetch(base + p);
      assert.strictEqual(r.status, 200, p);
    }
    const r = await fetch(`${base}/..%2fserver.js`);
    assert.strictEqual(r.status, 404);
  } finally {
    await show.close();
  }
});

test('a night is recorded once phones join, and replay can list and fetch it', async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'cc-rec-'));
  const show = createShow({ port: 0, host: '127.0.0.1', quiet: true, record: true, recordingsDir: dir });
  await show.listen();
  const port = show.server.address().port;
  try {
    const phone = await open(`ws://127.0.0.1:${port}/ws?role=phone&id=rec1`);
    phone.send(JSON.stringify({ type: 'motion', x: 0.4, y: 0, shake: 0.8 }));
    await new Promise((r) => setTimeout(r, 1300));
    const list = await (await fetch(`http://127.0.0.1:${port}/api/recordings`)).json();
    assert.strictEqual(list.length, 1);
    const text = await (await fetch(`http://127.0.0.1:${port}/recordings/${list[0].name}`)).text();
    const lines = text.trim().split('\n').map((l) => JSON.parse(l));
    assert.strictEqual(lines[0].kind, 'meta');
    assert.ok(lines.slice(1).every((f) => f.n === 1 && typeof f.e === 'number'));
    assert.ok(!text.includes('rec1'), 'recordings hold crowd totals only, never phone ids');
    phone.close();
  } finally {
    await show.close();
    fs.rmSync(dir, { recursive: true, force: true });
  }
});
