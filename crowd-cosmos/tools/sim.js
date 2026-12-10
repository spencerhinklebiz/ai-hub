#!/usr/bin/env node
// Rehearsal crowd: connects N fake phones to a running show server and plays them like a real room.
// Usage: node tools/sim.js [count=50] [url=ws://localhost:8080/ws]
const WebSocket = require('ws');
const { SimCrowd } = require('../public/shared/simcrowd.js');

const count = +(process.argv[2] || 50);
const url = process.argv[3] || `ws://localhost:${process.env.PORT || 8080}/ws`;
const sim = new SimCrowd(count, { seed: Date.now() % 100000 });
const sockets = new Map();
let open = 0;

for (const p of sim.people) {
  const ws = new WebSocket(`${url}?role=phone&id=${p.id}`);
  ws.on('open', () => { open++; if (open === count) console.log(`${count} rehearsal phones connected to ${url}`); });
  ws.on('error', (e) => { console.error('connect failed:', e.message); process.exit(1); });
  sockets.set(p.id, ws);
}

setInterval(() => {
  for (const [id, msg] of sim.step(Date.now())) {
    const ws = sockets.get(id);
    if (ws && ws.readyState === 1) ws.send(JSON.stringify(msg));
  }
}, 100);

process.on('SIGINT', () => { for (const ws of sockets.values()) ws.close(); process.exit(0); });
