// Syphon input (macOS only). Resolume Arena publishes its output as a Syphon server;
// this receives it with node-syphon's Metal client as an IOSurface (zero copy) and hands it
// to the window with Electron's experimental sharedTexture API.
//
// Not tested on a Mac yet: built from node-syphon 1.6.0's README (Electron 44 example).
// Every failure is reported to the window instead of crashing.

'use strict';

let syphon = null;
let loadError = null;
try {
  if (process.platform === 'darwin') syphon = require('node-syphon');
  else loadError = 'Syphon is macOS only.';
} catch (e) {
  loadError = `node-syphon did not load: ${e.message}`;
}

const NAME = 'SyphonServerDescriptionNameKey';
const APP = 'SyphonServerDescriptionAppNameKey';
const UUID = 'SyphonServerDescriptionUUIDKey';

class SyphonInput {
  constructor(getWindow, notify) {
    this.getWindow = getWindow;
    this.notify = notify; // (status) => void
    this.directory = null;
    this.client = null;
    this.current = null;
    this.frames = 0;
    this.busy = false;
  }

  available() {
    return { ok: !!syphon, error: loadError };
  }

  listen() {
    if (!syphon || this.directory) return;
    try {
      this.directory = new syphon.SyphonServerDirectory();
      const update = () => this.notify(this.status());
      this.directory.on('announce', update);
      this.directory.on('retire', update);
      this.directory.on('update', update);
      this.directory.on('error', (e) => this.notify({ ...this.status(), error: String(e) }));
      this.directory.listen();
    } catch (e) {
      loadError = `Syphon directory failed: ${e.message}`;
    }
  }

  // node-syphon only announces servers that start after listen(): if Resolume was already
  // running, restarting the directory (or Resolume's output) makes it show up.
  refresh() {
    if (this.directory) { try { this.directory.dispose(); } catch {} this.directory = null; }
    this.listen();
    return this.status();
  }

  servers() {
    if (!this.directory) return [];
    return (this.directory.servers || []).map((s) => ({ uuid: s[UUID], name: s[NAME], app: s[APP] }));
  }

  connect(uuid) {
    this.disconnect();
    if (!syphon) return { ok: false, error: loadError };
    const desc = (this.directory?.servers || []).find((s) => s[UUID] === uuid);
    if (!desc) return { ok: false, error: 'That Syphon server is gone. Refresh the list.' };
    let sharedTexture;
    try { ({ sharedTexture } = require('electron')); } catch {}
    if (!sharedTexture) return { ok: false, error: 'This Electron build has no sharedTexture API.' };
    try {
      this.client = new syphon.SyphonMetalClient(desc);
      this.current = { uuid, name: desc[NAME], app: desc[APP] };
      this.client.on('texture', async (texture) => {
        const win = this.getWindow();
        // Drop frames while the previous one is still in flight: only the newest matters.
        if (this.busy || !win || win.isDestroyed()) { texture.release(); return; }
        this.busy = true;
        let imported = null;
        try {
          imported = sharedTexture.importSharedTexture({
            textureInfo: {
              pixelFormat: 'bgra',
              codedSize: { width: texture.width, height: texture.height },
              handle: { ioSurface: texture.surface },
            },
          });
          await sharedTexture.sendSharedTexture({ frame: win.webContents.mainFrame, importedSharedTexture: imported });
          this.frames++;
        } catch (e) {
          this.notify({ ...this.status(), error: `Syphon frame: ${e.message}` });
        } finally {
          if (imported) imported.release();
          texture.release();
          this.busy = false;
        }
      });
      return { ok: true };
    } catch (e) {
      return { ok: false, error: e.message };
    }
  }

  disconnect() {
    if (this.client) { try { this.client.dispose(); } catch {} }
    this.client = null;
    this.current = null;
  }

  status() {
    return { available: !!syphon, error: loadError, servers: this.servers(), current: this.current, frames: this.frames };
  }
}

module.exports = { SyphonInput };
