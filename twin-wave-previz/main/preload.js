'use strict';

// Bridge between the window and the main process. Context isolation is off (see main.js),
// so this sets window.previz directly and Syphon VideoFrames pass through untouched.

const { ipcRenderer } = require('electron');

let sharedTexture = null;
try { ({ sharedTexture } = require('electron')); } catch {}

const listeners = { syphonFrame: null };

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
  saveText: (title, defaultName, text) => ipcRenderer.invoke('save-text', { title, defaultName, text }),
  saveBinary: (title, defaultName, data) => ipcRenderer.invoke('save-binary', { title, defaultName, data }),
  saveFilesToFolder: (title, files) => ipcRenderer.invoke('save-files-to-folder', { title, files }),
  dmxConfig: (cfg) => ipcRenderer.invoke('dmx-config', cfg),
  dmxJoin: (universes) => ipcRenderer.invoke('dmx-join', universes),
  onDmx: (fn) => ipcRenderer.on('dmx-frame', (_e, d) => fn(d)),
  onDmxStatus: (fn) => ipcRenderer.on('dmx-status', (_e, s) => fn(s)),
  onMenu: (fn) => ipcRenderer.on('menu', (_e, cmd) => fn(cmd)),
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
