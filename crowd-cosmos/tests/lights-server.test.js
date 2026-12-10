const test = require('node:test');
const assert = require('node:assert');
const dgram = require('dgram');
const http = require('http');
const fs = require('fs');
const os = require('os');
const path = require('path');
const WebSocket = require('ws');
const { createShow } = require('../server.js');
const { artDmxPacket, sacnPacket, pollReply, parseArtNet } = require('../lib/artnet.js');
const { twilioSignature } = require('../lib/texts.js');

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
      if (hit) { clearInterval(iv); resolve(hit); } else if (Date.now() - t0 > (ms || 2000)) { clearInterval(iv); reject(new Error('timeout waiting')); }
    }, 10);
  });
}
const sendJ = (ws, o) => ws.send(JSON.stringify(o));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
function post(port, p, body, headers) {
  return new Promise((resolve, reject) => {
    const req = http.request({ host: '127.0.0.1', port, path: p, method: 'POST', headers: Object.assign({ 'content-type': 'application/x-www-form-urlencoded' }, headers || {}) }, (res) => {
      let d = ''; res.on('data', (c) => { d += c; }); res.on('end', () => resolve({ status: res.statusCode, body: d }));
    });
    req.on('error', reject); req.end(body);
  });
}

async function setup(extra) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'cc-lights-'));
  fs.mkdirSync(path.join(dir, 'shows'));
  fs.writeFileSync(path.join(dir, 'shows', 'test.json'), JSON.stringify({ name: 'Test show', cues: [{ at: 0, fx: 'solid', color: '#00ff00' }, { at: 0.5, fx: 'wave', color: '#ffffff' }] }));
  const show = createShow(Object.assign({
    port: 0, host: '127.0.0.1', quiet: true, record: false, controlKey: 'kk', artnet: true, sacn: true, artnetPort: 0, sacnPort: 0, pixels: '4x2',
    showsDir: path.join(dir, 'shows'), signups: true, signupsFile: path.join(dir, 'signups.csv'), twilioToken: 'tok', publicUrl: 'https://show.example',
  }, extra || {}));
  await show.listen();
  await sleep(50);
  const port = show.server.address().port;
  const base = `ws://127.0.0.1:${port}/ws`;
  return { show, port, base, dir };
}

test('phone lights: clock, cues, Art-Net and sACN pixels, discovery', async () => {
  const { show, base } = await setup();
  try {
    const control = await open(`${base}?role=control&key=kk`);
    const screen = await open(`${base}?role=screen`);
    // A phone from the front-left section QR, and one from the back-right.
    const a = await open(`${base}?role=phone&id=phoneA1&z=0.0.2.2&zn=Front%20left`);
    const b = await open(`${base}?role=phone&id=phoneB2&z=1.1.2.2`);
    const na = await waitFor(a, (m) => m.type === 'node');
    assert.ok(na.pos.x < 0.5 && na.pos.y < 0.5 && na.zone.name === 'Front left');
    const nb = await waitFor(b, (m) => m.type === 'node');
    assert.ok(nb.pos.x > 0.5 && nb.pos.y > 0.5);

    sendJ(a, { type: 'clock', c: 123 });
    const clk = await waitFor(a, (m) => m.type === 'clock');
    assert.strictEqual(clk.c, 123);
    assert.ok(Math.abs(clk.s - Date.now()) < 1000);

    sendJ(control, { type: 'cue', cue: { fx: 'wave', color: '#ff0000', dir: 'fb', period: 99, evil: '<script>' } });
    const cue = await waitFor(b, (m) => m.type === 'cue' && m.cue.fx === 'wave');
    assert.ok(cue.cue.t0 > Date.now() - 50, 'cue starts slightly in the future');
    assert.strictEqual(cue.cue.period, 30, 'numbers are clamped');
    assert.strictEqual(cue.cue.evil, undefined, 'unknown fields are dropped');
    await waitFor(screen, (m) => m.type === 'cue' && m.cue.fx === 'wave');
    sendJ(control, { type: 'cue', cue: { fx: 'nope' } });
    sendJ(control, { type: 'cue', cue: { fx: 'strobe', hz: 30 } });
    const st = await waitFor(a, (m) => m.type === 'cue' && m.cue.fx === 'strobe');
    assert.strictEqual(st.cue.hz, 3, 'strobe capped at 3 Hz');

    // Live pixels: Lightkey sends a 4×2 grid. Front-left pixel red, back-right pixel blue.
    sendJ(control, { type: 'cue', cue: { fx: 'pixel' } });
    await waitFor(a, (m) => m.type === 'cue' && m.cue.fx === 'pixel');
    const grid = new Uint8Array(4 * 2 * 3);
    const set = (c, r, rgb) => grid.set(rgb, (r * 4 + c) * 3);
    for (let c = 0; c < 4; c++) for (let r = 0; r < 2; r++) set(c, r, c < 2 && r === 0 ? [255, 0, 0] : [0, 0, 255]);
    const udp = dgram.createSocket('udp4');
    const anPort = show.lightIn.sockets[0].address().port, sacnPort = show.lightIn.sockets[1].address().port;
    udp.send(artDmxPacket(0, grid), anPort, '127.0.0.1');
    const pa = await waitFor(a, (m) => m.type === 'px');
    const pb = await waitFor(b, (m) => m.type === 'px');
    assert.deepStrictEqual(pa.c, [255, 0, 0]);
    assert.deepStrictEqual(pb.c, [0, 0, 255]);
    // sACN (universe 1) turns everything green.
    a.inbox.length = 0;
    for (let i = 0; i < grid.length; i += 3) grid.set([0, 255, 0], i);
    await sleep(60);
    udp.send(sacnPacket(1, grid), sacnPort, '127.0.0.1');
    const pa2 = await waitFor(a, (m) => m.type === 'px');
    assert.deepStrictEqual(pa2.c, [0, 255, 0]);
    // The screen gets the grid too.
    await waitFor(screen, (m) => m.type === 'state' && m.state.grid);
    // ArtPoll gets an ArtPollReply so the desk can find us.
    const poll = Buffer.alloc(14); Buffer.from('Art-Net\0', 'latin1').copy(poll); poll.writeUInt16LE(0x2000, 8); poll[11] = 14;
    const reply = await new Promise((resolve) => {
      const r = dgram.createSocket('udp4');
      // The reply goes to port 6454 on the sender; we can't bind that in a test, so check the packet builder instead.
      resolve(pollReply('10.0.0.5', { universe: 0, universes: 1 })); r.close();
    });
    assert.strictEqual(reply.length, 239);
    assert.strictEqual(parseArtNet(reply).code, 0x2100);
    assert.deepStrictEqual([...reply.subarray(10, 14)], [10, 0, 0, 5]);
    udp.close();
    const status = await waitFor(control, (m) => m.type === 'status' && m.input && m.input.packets >= 2, 3000);
    assert.ok(status.input.live);
    for (const w of [a, b, control, screen]) w.close();
  } finally { await show.close(); }
});

test('golden ticket, vote, duets, mapping, keepsake, show file', async () => {
  const { show, base, dir } = await setup();
  try {
    const control = await open(`${base}?role=control&key=kk`);
    const screen = await open(`${base}?role=screen`);
    const phones = [];
    for (let i = 0; i < 4; i++) {
      const p = await open(`${base}?role=phone&id=phone${i}xx`);
      sendJ(p, { type: 'pos', x: i * 0.3, y: i * 0.3 });
      phones.push(p);
    }
    await sleep(80);

    sendJ(control, { type: 'golden', note: 'Come to the merch table' });
    const g = await waitFor(control, (m) => m.type === 'golden');
    assert.match(g.code, /^[A-Z0-9]{4}$/);
    await waitFor(screen, (m) => m.type === 'golden');
    const winners = phones.filter((p) => p.inbox.some((m) => m.type === 'golden'));
    assert.strictEqual(winners.length, 1);
    assert.strictEqual(winners[0].inbox.find((m) => m.type === 'golden').code, g.code);

    sendJ(control, { type: 'vote', vote: { question: 'Next colour?', seconds: 30, options: [{ label: 'Red', color: '#ff0000' }, { label: 'Blue', color: '#0000ff' }] } });
    const v = await waitFor(phones[0], (m) => m.type === 'vote');
    sendJ(phones[0], { type: 'vote', id: v.vote.id, choice: 1 });
    sendJ(phones[1], { type: 'vote', id: v.vote.id, choice: 1 });
    sendJ(phones[2], { type: 'vote', id: v.vote.id, choice: 0 });
    sendJ(phones[3], { type: 'vote', id: v.vote.id, choice: 9 }); // out of range: ignored
    await waitFor(screen, (m) => m.type === 'voteTally' && m.counts[1] === 2 && m.counts[0] === 1);
    sendJ(control, { type: 'voteEnd' });
    const end = await waitFor(phones[3], (m) => m.type === 'voteEnd');
    assert.strictEqual(end.winner, 1);
    await waitFor(phones[3], (m) => m.type === 'cue' && m.cue.fx === 'pulse' && m.cue.color === '#0000ff');

    sendJ(control, { type: 'duets', pairs: 1 });
    const inDuet = [];
    for (const p of phones) { await sleep(5); if (p.inbox.some((m) => m.type === 'duet')) inDuet.push(p); }
    await waitFor(screen, (m) => m.type === 'duets' && m.pairs.length === 1);
    const paired = phones.filter((p) => p.inbox.some((m) => m.type === 'duet'));
    assert.strictEqual(paired.length, 2);
    const [d1, d2] = paired.map((p) => p.inbox.find((m) => m.type === 'duet'));
    assert.strictEqual(d1.mark, d2.mark);
    assert.ok(d1.hint.text.length > 3);
    sendJ(paired[0], { type: 'duetFound' });
    await waitFor(paired[0], (m) => m.type === 'duetWaiting');
    sendJ(paired[1], { type: 'duetFound' });
    await waitFor(paired[0], (m) => m.type === 'duetDone');
    await waitFor(screen, (m) => m.type === 'duets' && m.pairs[0].done);

    sendJ(control, { type: 'map', frameMs: 150 });
    const map = await waitFor(phones[2], (m) => m.type === 'map');
    assert.ok(map.idx >= 1 && map.plan.frames > 10);
    sendJ(control, { type: 'mapResult', points: [{ idx: map.idx, x: 0.9, y: 0.1 }] });
    const node = await waitFor(phones[2], (m) => m.type === 'node' && m.mapped);
    assert.deepStrictEqual(node.pos, { x: 0.9, y: 0.1 });

    sendJ(control, { type: 'keepsake', title: 'Night one' });
    const k = await waitFor(phones[1], (m) => m.type === 'keepsake');
    assert.strictEqual(k.data.title, 'Night one');
    assert.strictEqual(k.data.you.votes, 1);
    assert.strictEqual(k.data.signups, true);
    sendJ(phones[1], { type: 'signup', email: 'fan@example.com', consent: true });
    await waitFor(phones[1], (m) => m.type === 'signupAck' && m.ok);
    sendJ(phones[2], { type: 'signup', email: 'not an email', consent: true });
    await waitFor(phones[2], (m) => m.type === 'signupAck' && !m.ok);
    const csv = fs.readFileSync(path.join(dir, 'signups.csv'), 'utf8');
    assert.match(csv, /fan@example\.com/);
    assert.doesNotMatch(csv, /phone1xx/, 'signups never hold phone ids');

    sendJ(control, { type: 'show', name: 'test' });
    const sh = await waitFor(phones[0], (m) => m.type === 'show' && m.show);
    assert.strictEqual(sh.show.cues.length, 2);
    await waitFor(phones[0], (m) => m.type === 'cue' && m.cue.color === '#00ff00', 3000);
    sendJ(control, { type: 'show', name: '../../etc/passwd' });
    sendJ(control, { type: 'showStop' });
    await waitFor(phones[0], (m) => m.type === 'show' && m.show === null);
    for (const w of [...phones, control, screen]) w.close();
  } finally { await show.close(); }
});

test('text-in: moderation, review, routes, SSE feed and SMS signatures', async () => {
  const { show, base, port } = await setup();
  try {
    const control = await open(`${base}?role=control&key=kk`);
    const screen = await open(`${base}?role=screen`);
    const phone = await open(`${base}?role=phone&id=texter1`);
    const phone2 = await open(`${base}?role=phone&id=texter2`);
    const phone3 = await open(`${base}?role=phone&id=texter3`);

    // SSE feed for other visualizers.
    const feed = [];
    const sseReq = http.get({ host: '127.0.0.1', port, path: '/api/texts/stream?key=kk' }, (res) => res.on('data', (d) => feed.push(String(d))));
    const noKey = await new Promise((r) => http.get({ host: '127.0.0.1', port, path: '/api/texts/stream' }, (res) => { r(res.statusCode); res.resume(); }));
    assert.strictEqual(noKey, 403);

    sendJ(phone, { type: 'text', text: 'we love the moon tonight' });
    const ack = await waitFor(phone, (m) => m.type === 'textAck');
    assert.strictEqual(ack.status, 'queued');
    sendJ(phone, { type: 'text', text: 'again' });
    const slow = await waitFor(phone, (m) => m.type === 'textAck' && m.status === 'slow');
    assert.ok(slow);
    sendJ(phone2, { type: 'text', text: 'visit www.spam.com' });
    assert.strictEqual((await waitFor(phone2, (m) => m.type === 'textAck')).status, 'rejected');
    sendJ(phone3, { type: 'text', text: 'f u c k this' });
    const bad = await waitFor(phone3, (m) => m.type === 'textAck');
    assert.strictEqual(bad.status, 'rejected');

    const st = await waitFor(control, (m) => m.type === 'status' && m.texts.pending.length === 1);
    const msg = st.texts.pending[0];
    assert.strictEqual(msg.mood, 'love');
    assert.ok(!JSON.stringify(st.texts).includes('texter1'), 'phone ids never reach the desk');
    sendJ(control, { type: 'textApprove', id: msg.id, routes: ['screen', 'crowd', 'osc'] });
    const shown = await waitFor(screen, (m) => m.type === 'text');
    assert.strictEqual(shown.msg.text, 'we love the moon tonight');
    assert.deepStrictEqual(shown.routes, ['screen', 'crowd', 'osc']);
    assert.ok(shown.words.some(([w]) => w === 'moon'));
    const crowdCue = await waitFor(phone2, (m) => m.type === 'cue' && m.cue.fx === 'text');
    assert.strictEqual(crowdCue.cue.text, 'WE LOVE THE MOON TONIGHT');
    await sleep(100);
    assert.ok(feed.join('').includes('we love the moon tonight'));
    sseReq.destroy();

    // SMS: a correctly signed Twilio webhook is accepted; a forged one is refused.
    const params = { Body: 'hello from the balcony', From: '+15551234567' };
    const sig = twilioSignature('tok', 'https://show.example/sms', params);
    const ok = await post(port, '/sms', new URLSearchParams(params).toString(), { 'x-twilio-signature': sig });
    assert.strictEqual(ok.status, 200);
    assert.match(ok.body, /<Message>Got it/);
    const forged = await post(port, '/sms', new URLSearchParams(params).toString(), { 'x-twilio-signature': 'nope' });
    assert.strictEqual(forged.status, 403);
    const st2 = await waitFor(control, (m) => m.type === 'status' && m.texts.pending.some((p) => p.source === 'sms'));
    assert.ok(!JSON.stringify(st2.texts).includes('5551234567'), 'phone numbers are never kept');

    // Auto mode: approved straight away with the default routes. The API needs the key.
    sendJ(control, { type: 'textMode', mode: 'auto' });
    await sleep(80);
    const denied = await post(port, '/api/text', JSON.stringify({ text: 'hi' }), { 'content-type': 'application/json' });
    assert.strictEqual(denied.status, 403);
    const viaApi = await post(port, '/api/text?key=kk', JSON.stringify({ text: 'sunshine' }), { 'content-type': 'application/json' });
    assert.strictEqual(JSON.parse(viaApi.body).status, 'approved');
    await waitFor(screen, (m) => m.type === 'text' && m.msg.text === 'sunshine');
    for (const w of [control, screen, phone, phone2, phone3]) w.close();
  } finally { await show.close(); }
});

test('a phone that only answers clock pings stays in the room with its spot', async () => {
  let now = Date.now();
  const { show, base } = await setup({ now: () => now });
  try {
    const p = await open(`${base}?role=phone&id=stillphone&z=1.0.2.2`);
    const node = await waitFor(p, (m) => m.type === 'node');
    for (let i = 0; i < 10; i++) { now += 3000; sendJ(p, { type: 'clock', c: i }); await sleep(30); } // 30 s, pings only
    const c = show.crowd.clients.get('stillphone');
    assert.ok(c, 'still in the crowd');
    assert.deepStrictEqual(c.pos, node.pos);
    p.close();
  } finally { await show.close(); }
});
