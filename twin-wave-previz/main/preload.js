'use strict';

// Bridge between the window and the main process. Context isolation is off (see main.js),
// so this sets window.previz directly and Syphon VideoFrames pass through untouched.

const { ipcRenderer } = require('electron');

let sharedTexture = null;
try { ({ sharedTexture } = require('electron')); } catch {}

const listeners = { syphonFrame: null, dmx: [], dmxStatus: [] };

// DMX arrives straight from the DMX process over a MessagePort (not through the main
// process), so a busy main process cannot hold it up. A new port replaces the old one
// if the DMX process restarts.
let dmxPort = null;
ipcRenderer.on('dmx-port', (e) => {
  if (dmxPort) try { dmxPort.close(); } catch {}
  dmxPort = e.ports[0];
  dmxPort.onmessage = ({ data }) => {
    if (data.type === 'frame') for (const fn of listeners.dmx) fn(data.dirty);
    else if (data.type === 'status') for (const fn of listeners.dmxStatus) fn(data.status);
  };
  dmxPort.start();
});

// The receiver must be registered before the main process sends anything.
if (sharedTexture && typeof sharedTexture.setSharedTextureReceiver === 'function') {
  sharedTexture.setSharedTextureReceiver(async ({ importedSharedTexture }) => {
    try {
      if (listeners.syphonFrame) listeners.syphonFrame(importedSharedTexture.getVideoFrame());
    } finally {
      importedSharedTexture.release();
    }
  });
}

window.previz = {
  isElectron: true,
  appInfo: () => ipcRenderer.invoke('app-info'),
  getSettings: () => ipcRenderer.invoke('get-settings'),
  setSettings: (s) => ipcRenderer.invoke('set-settings', s),
  readBundled: (name) => ipcRenderer.invoke('read-bundled', name),
  readFile: (file) => ipcRenderer.invoke('read-file', file),
  openJSON: (title) => ipcRenderer.invoke('open-json', title),
  openFile: (title, extensions, opts = {}) => ipcRenderer.invoke('open-file', { title, extensions, ...opts }),
  readBinary: (file) => ipcRenderer.invoke('read-binary', { file }),
  saveText: (title, defaultName, text) => ipcRenderer.invoke('save-text', { title, defaultName, text }),
  htmlToPdf: (html) => ipcRenderer.invoke('html-to-pdf', html),
  saveBinary: (title, defaultName, data) => ipcRenderer.invoke('save-binary', { title, defaultName, data }),
  saveFilesToFolder: (title, files) => ipcRenderer.invoke('save-files-to-folder', { title, files }),
  dmxConfig: (cfg) => ipcRenderer.invoke('dmx-config', cfg),
  dmxJoin: (universes) => ipcRenderer.invoke('dmx-join', universes),
  onDmx: (fn) => listeners.dmx.push(fn),
  onDmxStatus: (fn) => listeners.dmxStatus.push(fn),
  onMenu: (fn) => ipcRenderer.on('menu', (_e, cmd) => fn(cmd)),
  askMicrophone: () => ipcRenderer.invoke('ask-microphone'),
  defaultRecordFolder: () => ipcRenderer.invoke('default-record-folder'),
  chooseFolder: (title) => ipcRenderer.invoke('choose-folder', title),
  showInFolder: (folder, name) => ipcRenderer.invoke('show-in-folder', { folder, name }),
  recOpen: (folder, name) => ipcRenderer.invoke('rec-open', { folder, name }),
  recWrite: (id, data) => ipcRenderer.invoke('rec-write', { id, data }),
  recClose: (id) => ipcRenderer.invoke('rec-close', id),
  phone: {
    start: () => ipcRenderer.invoke('phone-start'),
    stop: () => ipcRenderer.invoke('phone-stop'),
    status: () => ipcRenderer.invoke('phone-status'),
    qr: (text) => ipcRenderer.invoke('phone-qr', text),
    sendFrame: (data) => ipcRenderer.send('phone-frame', data),
    exportResult: (r) => ipcRenderer.send('phone-export-result', r),
    setInfo: (info) => ipcRenderer.send('phone-info', info),
    onStatus: (fn) => ipcRenderer.on('phone-status', (_e, s) => fn(s)),
    onLive: (fn) => ipcRenderer.on('phone-live', (_e, on) => fn(on)),
    onPose: (fn) => ipcRenderer.on('phone-pose', (_e, p) => fn(p)),
    onExport: (fn) => ipcRenderer.on('phone-export', (_e, id, look) => fn(id, look)),
  },
  updates: {
    check: (opts) => ipcRenderer.invoke('update-check', opts || {}),
  },
  onUpdateStatus: (fn) => ipcRenderer.on('update-status', (_e, s) => fn(s)),
  syphon: {
    hasSharedTexture: !!sharedTexture,
    status: () => ipcRenderer.invoke('syphon-status'),
    refresh: () => ipcRenderer.invoke('syphon-refresh'),
    connect: (uuid) => ipcRenderer.invoke('syphon-connect', uuid),
    disconnect: () => ipcRenderer.invoke('syphon-disconnect'),
    onStatus: (fn) => ipcRenderer.on('syphon-status', (_e, s) => fn(s)),
    onFrame: (fn) => { listeners.syphonFrame = fn; },
  },
};
