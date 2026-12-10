/* global ClockSync */
// Shared connection for the operator pages: a keyed control socket, plus a clock in step with the server.
window.Desk = (function () {
  const key = new URLSearchParams(location.search).get('key') || '';
  const listeners = [];
  const clock = typeof ClockSync !== 'undefined' ? new ClockSync.ClockSync() : null;
  let ws = null;
  function connect() {
    ws = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws?role=control&key=${encodeURIComponent(key)}`);
    ws.onopen = () => {
      if (clock) { let n = 0; const sock = ws; const ping = () => { if (sock !== ws || sock.readyState !== 1) return; send({ type: 'clock', c: Date.now() }); setTimeout(ping, ++n < 8 ? 150 : 2000); }; ping(); }
      listeners.forEach((f) => f({ type: '_open' }));
    };
    ws.onmessage = (e) => {
      const m = JSON.parse(e.data);
      if (m.type === 'clock' && clock) clock.add(m.c, m.s, Date.now());
      listeners.forEach((f) => f(m));
    };
    ws.onclose = (e) => {
      listeners.forEach((f) => f({ type: '_close', code: e.code }));
      if (e.code === 4001) { const el = document.getElementById('err'); if (el) el.textContent = 'This page needs the key the server printed when it started (…?key=…).'; return; }
      setTimeout(connect, 1000);
    };
  }
  function send(o) { if (ws && ws.readyState === 1) ws.send(JSON.stringify(o)); }
  if (!new URLSearchParams(location.search).has('demo')) connect();
  return { key, on: (f) => listeners.push(f), send, clock, link: (p) => `${p}?key=${encodeURIComponent(key)}` };
})();
