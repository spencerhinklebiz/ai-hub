'use strict';

const { app, BrowserWindow, ipcMain, dialog, Menu, shell } = require('electron');
const path = require('path');
const fs = require('fs');
const { DmxReceiver } = require('./dmx');
const { SyphonInput } = require('./syphon');

const ROOT = path.join(__dirname, '..');
const SETTINGS_FILE = () => path.join(app.getPath('userData'), 'settings.json');

let win = null;
const dmx = new DmxReceiver();
const syphon = new SyphonInput(() => win, (s) => send('syphon-status', s));

function send(channel, payload) {
  if (win && !win.isDestroyed()) win.webContents.send(channel, payload);
}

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
  win.loadFile(path.join(ROOT, 'renderer', 'index.html'));
  win.on('closed', () => (win = null));
}

function buildMenu() {
  const isMac = process.platform === 'darwin';
  const template = [
    ...(isMac ? [{ role: 'appMenu' }] : []),
    {
      label: 'File',
      submenu: [
        { label: 'Open Stages File…', accelerator: 'CmdOrCtrl+O', click: () => send('menu', 'open-stages') },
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

ipcMain.handle('save-files-to-folder', async (_e, { title, files }) => {
  const r = await dialog.showOpenDialog(win, { title, properties: ['openDirectory', 'createDirectory'] });
  if (r.canceled || !r.filePaths[0]) return null;
  for (const f of files) fs.writeFileSync(path.join(r.filePaths[0], path.basename(f.name)), Buffer.from(f.data));
  return r.filePaths[0];
});

ipcMain.handle('dmx-config', async (_e, cfg) => { await dmx.start(cfg); return dmx.status(); });
ipcMain.handle('dmx-join', (_e, universes) => { dmx.joinSacnUniverses(universes); return dmx.status(); });
ipcMain.handle('syphon-status', () => { syphon.listen(); return syphon.status(); });
ipcMain.handle('syphon-refresh', () => syphon.refresh());
ipcMain.handle('syphon-connect', (_e, uuid) => syphon.connect(uuid));
ipcMain.handle('syphon-disconnect', () => { syphon.disconnect(); return true; });
ipcMain.handle('app-info', () => ({ version: app.getVersion(), platform: process.platform, electron: process.versions.electron }));

// ---------- lifecycle ----------

app.whenReady().then(async () => {
  buildMenu();
  createWindow();
  const saved = readJSON(SETTINGS_FILE(), {});
  await dmx.start(saved.dmx || undefined);
  // ~44 Hz: DMX's own maximum refresh rate.
  setInterval(() => {
    const dirty = dmx.takeDirty();
    if (Object.keys(dirty).length) send('dmx-frame', dirty);
  }, 23);
  setInterval(() => send('dmx-status', dmx.status()), 1000);
  app.on('activate', () => { if (BrowserWindow.getAllWindows().length === 0) createWindow(); });
});

app.on('window-all-closed', () => {
  syphon.disconnect();
  dmx.stop();
  app.quit();
});
