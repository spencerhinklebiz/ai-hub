'use strict';

// DMX receiver in its own process (Electron utilityProcess).
// It sends frames straight to the window over a MessagePort, so nothing that keeps
// the main process busy (Syphon, file writes, dialogs) can hold up or stop DMX.
//
// From the main process (parentPort):
//   { id, cmd: 'start', cfg }        -> { id, status }
//   { id, cmd: 'join', universes }   -> { id, status }
//   { cmd: 'port' } + ports[0]       the window's end of a MessageChannel
// To the window (MessagePort):
//   { type: 'frame', dirty }  ~44 Hz, only universes that changed
//   { type: 'status', status } once a second

const { DmxReceiver } = require('./dmx');

const dmx = new DmxReceiver();
let port = null;

function toWindow(msg) {
  if (!port) return;
  try { port.postMessage(msg); } catch { port = null; }
}

process.parentPort.on('message', async (e) => {
  const m = e.data || {};
  if (m.cmd === 'port') {
    if (port) try { port.close(); } catch {}
    port = e.ports[0] || null;
    if (port) port.start();
    toWindow({ type: 'status', status: dmx.status() });
    return;
  }
  try {
    if (m.cmd === 'start') await dmx.start(m.cfg || undefined);
    else if (m.cmd === 'join') dmx.joinSacnUniverses(m.universes || [1]);
    process.parentPort.postMessage({ id: m.id, status: dmx.status() });
  } catch (err) {
    process.parentPort.postMessage({ id: m.id, status: { ...dmx.status(), errors: [String(err && err.message || err)] } });
  }
});

// ~44 Hz: DMX's own maximum refresh rate.
setInterval(() => {
  const dirty = dmx.takeDirty();
  if (Object.keys(dirty).length) toWindow({ type: 'frame', dirty });
}, 23);
setInterval(() => toWindow({ type: 'status', status: dmx.status() }), 1000);
