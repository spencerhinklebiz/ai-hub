'use strict';

const { app, BrowserWindow, ipcMain, dialog, Menu, shell, systemPreferences, utilityProcess, MessageChannelMain } = require('electron');
const path = require('path');
const fs = require('fs');
const { SyphonInput } = require('./syphon');
const { Updater } = require('./updater');
const { PhoneServer } = require('./phone');

const ROOT = path.join(__dirname, '..');
const SETTINGS_FILE = () => path.join(app.getPath('userData'), 'settings.json');

let win = null;
const syphon = new SyphonInput(() => win, (s) => send('syphon-status', s));
const updater = new Updater(() => win, (s) => send('update-status', s));
let phone = null; // the phone link (made when first started, since it needs the app's folder)
const phoneServer = () => (phone ||= new PhoneServer({ userData: app.getPath('userData'), getWindow: () => win }));
const checkForUpdates = () => updater.check({ interactive: true });

function send(channel, payload) {
  if (win && !win.isDestroyed()) win.webContents.send(channel, payload);
}

// ---------- DMX (own process: see dmxWorker.js) ----------

const dmx = {
  proc: null,
  cfg: undefined,
  universes: null,
  pending: new Map(),
  nextId: 1,
  lastStatus: { artnet: false, sacn: false, universes: [], errors: ['DMX is starting.'], addresses: [] },

  spawn() {
    this.proc = utilityProcess.fork(path.join(__dirname, 'dmxWorker.js'), [], { serviceName: 'Twin Wave Previz DMX' });
    this.proc.on('message', (m) => {
      if (m && m.status) this.lastStatus = m.status;
      const done = m && this.pending.get(m.id);
      if (done) { this.pending.delete(m.id); done(m.status); }
    });
    this.proc.on('exit', () => {
      this.proc = null;
      for (const done of this.pending.values()) done(this.lastStatus);
      this.pending.clear();
      // restart unless the app is quitting
      if (!this.quitting) setTimeout(() => { this.spawn(); this.restore(); }, 500);
    });
  },

  call(msg) {
    if (!this.proc) return Promise.resolve(this.lastStatus);
    const id = this.nextId++;
    return new Promise((resolve) => {
      this.pending.set(id, resolve);
      this.proc.postMessage({ ...msg, id });
      setTimeout(() => { if (this.pending.delete(id)) resolve(this.lastStatus); }, 5000);
    });
  },

  start(cfg) { if (cfg) this.cfg = cfg; return this.call({ cmd: 'start', cfg: this.cfg }); },
  join(universes) { this.universes = universes; return this.call({ cmd: 'join', universes }); },
  async restore() { await this.start(); if (this.universes) await this.join(this.universes); this.connectWindow(); },

  // Give the window and the DMX process the two ends of a fresh channel.
  connectWindow() {
    if (!this.proc || !win || win.isDestroyed()) return;
    const { port1, port2 } = new MessageChannelMain();
    this.proc.postMessage({ cmd: 'port' }, [port1]);
    win.webContents.postMessage('dmx-port', null, [port2]);
  },

  stop() { this.quitting = true; if (this.proc) this.proc.kill(); },
};

function readJSON(file, fallback) {
  try { return JSON.parse(fs.readFileSync(file, 'utf8')); } catch { return fallback; }
}

function createWindow() {
  win = new BrowserWindow({
    width: 1600,
    height: 960,
    minWidth: 1100,
    minHeight: 700,
    backgroundColor: '#07080b',
    title: 'Twin Wave Previz',
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      // The window only ever loads this app's own local files (navigation to anything else is
      // blocked below). Context isolation is off so Syphon's VideoFrames reach the page
      // directly, as in node-syphon's tested Electron example. Node stays off in the page.
      contextIsolation: false,
      nodeIntegration: false,
      sandbox: false,
      backgroundThrottling: false,
    },
  });
  win.webContents.on('will-navigate', (e) => e.preventDefault());
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https:\/\//.test(url)) shell.openExternal(url);
    return { action: 'deny' };
  });
  win.webContents.on('did-finish-load', () => dmx.connectWindow());
  win.loadFile(path.join(ROOT, 'renderer', 'index.html'));
  win.on('closed', () => (win = null));
}

function buildMenu() {
  const isMac = process.platform === 'darwin';
  const template = [
    ...(isMac ? [{
      label: app.name,
      submenu: [
        { role: 'about' },
        { label: 'Check for Updates…', click: checkForUpdates },
        { type: 'separator' },
        { role: 'services' },
        { type: 'separator' },
        { role: 'hide' }, { role: 'hideOthers' }, { role: 'unhide' },
        { type: 'separator' },
        { role: 'quit' },
      ],
    }] : []),
    {
      label: 'File',
      submenu: [
        { label: 'Open Stages File…', accelerator: 'CmdOrCtrl+O', click: () => send('menu', 'open-stages') },
        { type: 'separator' },
        { label: 'Import from Lightkey…', accelerator: 'CmdOrCtrl+I', click: () => send('menu', 'import-lightkey') },
        { type: 'separator' },
        { label: 'Open Show…', accelerator: 'CmdOrCtrl+Shift+O', click: () => send('menu', 'open-show') },
        { label: 'Save Show…', accelerator: 'CmdOrCtrl+S', click: () => send('menu', 'save-show') },
        { type: 'separator' },
        { label: 'Export Projector Masks…', click: () => send('menu', 'export-masks') },
        { label: 'Save Screenshot…', accelerator: 'CmdOrCtrl+Shift+S', click: () => send('menu', 'screenshot') },
        { type: 'separator' },
        isMac ? { role: 'close' } : { role: 'quit' },
      ],
    },
    { role: 'editMenu' },
    {
      label: 'View',
      submenu: [
        { label: 'Toggle Panels', accelerator: 'Tab', click: () => send('menu', 'toggle-panels') },
        { type: 'separator' },
        { role: 'togglefullscreen' },
        { role: 'toggleDevTools' },
      ],
    },
    {
      role: 'help',
      submenu: [
        { label: 'Check for Updates…', click: checkForUpdates },
        { label: 'Releases on GitHub', click: () => shell.openExternal('https://github.com/spencerhinklebiz/ai-hub/releases') },
      ],
    },
  ];
  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}

// ---------- IPC ----------

ipcMain.handle('get-settings', () => readJSON(SETTINGS_FILE(), {}));
ipcMain.handle('set-settings', (_e, s) => {
  fs.mkdirSync(path.dirname(SETTINGS_FILE()), { recursive: true });
  fs.writeFileSync(SETTINGS_FILE(), JSON.stringify(s, null, 2));
  return true;
});

ipcMain.handle('read-bundled', (_e, name) => {
  // Only files from the app's own data folder.
  const file = path.join(ROOT, 'data', path.basename(name));
  return fs.existsSync(file) ? fs.readFileSync(file, 'utf8') : null;
});

ipcMain.handle('read-file', (_e, file) => {
  try { return { ok: true, text: fs.readFileSync(file, 'utf8'), path: file }; }
  catch (e) { return { ok: false, error: e.message }; }
});

ipcMain.handle('open-json', async (_e, title) => {
  const r = await dialog.showOpenDialog(win, { title, properties: ['openFile'], filters: [{ name: 'JSON', extensions: ['json'] }] });
  if (r.canceled || !r.filePaths[0]) return null;
  return { path: r.filePaths[0], text: fs.readFileSync(r.filePaths[0], 'utf8') };
});

ipcMain.handle('open-file', async (_e, { title, extensions, kind = 'Lightkey', maxMB = 50 }) => {
  const r = await dialog.showOpenDialog(win, { title, properties: ['openFile'], filters: [{ name: kind, extensions }, { name: 'All files', extensions: ['*'] }] });
  if (r.canceled || !r.filePaths[0]) return null;
  return readBinary(r.filePaths[0], maxMB);
});

// A file the user picked before (a background photo), read again at start-up.
ipcMain.handle('read-binary', (_e, { file, maxMB = 80 }) => {
  try { return readBinary(file, maxMB); } catch (e) { return { error: e.message }; }
});

function readBinary(file, maxMB) {
  if (fs.statSync(file).size > maxMB * 1024 * 1024) throw new Error(`That file is over ${maxMB} MB.`);
  return { path: file, name: path.basename(file), data: new Uint8Array(fs.readFileSync(file)) };
}

ipcMain.handle('save-text', async (_e, { title, defaultName, text }) => {
  const r = await dialog.showSaveDialog(win, { title, defaultPath: defaultName });
  if (r.canceled || !r.filePath) return null;
  fs.writeFileSync(r.filePath, text);
  return r.filePath;
});

ipcMain.handle('save-binary', async (_e, { title, defaultName, data }) => {
  const r = await dialog.showSaveDialog(win, { title, defaultPath: defaultName });
  if (r.canceled || !r.filePath) return null;
  fs.writeFileSync(r.filePath, Buffer.from(data));
  return r.filePath;
});

// design report: the renderer builds an HTML page; it is printed to PDF in a hidden window
ipcMain.handle('html-to-pdf', async (_e, html) => {
  const tmp = path.join(app.getPath('temp'), `twp-report-${process.pid}-${Date.now()}.html`);
  fs.writeFileSync(tmp, html);
  const w = new BrowserWindow({ show: false, width: 816, height: 1056, webPreferences: { offscreen: false, javascript: false, sandbox: true } });
  try {
    await w.loadFile(tmp);
    const pdf = await w.webContents.printToPDF({ pageSize: 'Letter', printBackground: true, margins: { marginType: 'custom', top: 0.4, bottom: 0.4, left: 0.4, right: 0.4 } });
    return new Uint8Array(pdf);
  } finally {
    w.destroy();
    fs.rmSync(tmp, { force: true });
  }
});

ipcMain.handle('save-files-to-folder', async (_e, { title, files }) => {
  const r = await dialog.showOpenDialog(win, { title, properties: ['openDirectory', 'createDirectory'] });
  if (r.canceled || !r.filePaths[0]) return null;
  for (const f of files) fs.writeFileSync(path.join(r.filePaths[0], path.basename(f.name)), Buffer.from(f.data));
  return r.filePaths[0];
});

ipcMain.handle('dmx-config', (_e, cfg) => dmx.start(cfg));
ipcMain.handle('dmx-join', (_e, universes) => dmx.join(universes));
ipcMain.handle('syphon-status', () => { syphon.listen(); return syphon.status(); });
ipcMain.handle('syphon-refresh', () => syphon.refresh());
ipcMain.handle('syphon-connect', (_e, uuid) => syphon.connect(uuid));
ipcMain.handle('syphon-disconnect', () => { syphon.disconnect(); return true; });
// ---- the phone link (QR code → AR snapshot and live look on a phone)
ipcMain.handle('phone-start', () => phoneServer().start());
ipcMain.handle('phone-stop', () => phoneServer().stop());
ipcMain.handle('phone-status', () => phoneServer().status());
ipcMain.handle('phone-qr', (_e, text) => require('qrcode').toDataURL(text, { margin: 1, width: 360, errorCorrectionLevel: 'M' }));
ipcMain.on('phone-frame', (_e, data) => phone && phone.pushFrame(data));
ipcMain.on('phone-export-result', (_e, r) => phone && phone.exportDone(r));
ipcMain.on('phone-info', (_e, info) => phoneServer().setInfo(info));
ipcMain.handle('app-info', () => ({ version: app.getVersion(), packaged: app.isPackaged, platform: process.platform, electron: process.versions.electron }));

// ---------- updates ----------
ipcMain.handle('update-check', (_e, opts) => updater.check({ interactive: !!(opts && opts.interactive) }));

// ---------- recording: files are written as the video arrives ----------
const recFiles = new Map();
let recSeq = 0;
ipcMain.handle('ask-microphone', async () => {
  if (process.platform !== 'darwin') return true;
  return systemPreferences.getMediaAccessStatus('microphone') === 'granted' || systemPreferences.askForMediaAccess('microphone');
});
ipcMain.handle('default-record-folder', () => path.join(app.getPath('videos'), 'Twin Wave Previz'));
ipcMain.handle('choose-folder', async (_e, title) => {
  const r = await dialog.showOpenDialog(win, { title, properties: ['openDirectory', 'createDirectory'] });
  return r.canceled || !r.filePaths[0] ? null : r.filePaths[0];
});
ipcMain.handle('show-in-folder', (_e, { folder, name }) => {
  const file = name ? path.join(folder, path.basename(name)) : null;
  if (file && fs.existsSync(file)) shell.showItemInFolder(file);
  else shell.openPath(folder);
});
ipcMain.handle('rec-open', async (_e, { folder, name }) => {
  fs.mkdirSync(folder, { recursive: true });
  const file = path.join(folder, path.basename(name));
  const fh = await fs.promises.open(file, 'w');
  const id = ++recSeq;
  recFiles.set(id, { fh, file });
  return id;
});
ipcMain.handle('rec-write', async (_e, { id, data }) => {
  const r = recFiles.get(id);
  if (!r) throw new Error('That recording file is not open.');
  await r.fh.write(Buffer.from(data.buffer, data.byteOffset, data.byteLength));
  return true;
});
ipcMain.handle('rec-close', async (_e, id) => {
  const r = recFiles.get(id);
  if (!r) return null;
  recFiles.delete(id);
  await r.fh.close();
  return r.file;
});

// ---------- lifecycle ----------

app.whenReady().then(async () => {
  buildMenu();
  const saved = readJSON(SETTINGS_FILE(), {});
  dmx.spawn();
  dmx.start(saved.dmx || undefined);
  createWindow();
  // quiet update check a little after start-up (shows a pill in the top bar if there is one)
  if (saved.autoUpdateCheck !== false) setTimeout(() => updater.check({ interactive: false }), 8000);
  app.on('activate', () => { if (BrowserWindow.getAllWindows().length === 0) createWindow(); });
});

app.on('will-quit', () => { if (phone) phone.stop(); });
app.on('window-all-closed', () => {
  for (const r of recFiles.values()) r.fh.close().catch(() => {});
  syphon.disconnect();
  dmx.stop();
  app.quit();
});
