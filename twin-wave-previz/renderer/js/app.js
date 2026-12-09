// Twin Wave Previz: the window. Loads the stage library, builds the chosen stage, drives every
// fixture from incoming DMX (Lightkey over Art-Net or sACN), and shows Resolume's canvas on the
// projection surfaces.

import * as THREE from 'three';
import { getBridge } from './bridge.js';
import { normaliseStages } from './stageLoader.js';
import { buildStage } from './stageBuilder.js';
import { createSharedUniforms } from './surfaces.js';
import { FixtureLibrary, Patch } from './patch.js';
import { FixtureRig } from './fixtures.js';
import { Projection, DEFAULT_LAYOUT } from './projection.js';
import { CameraRig } from './camera.js';
import { buildPanels } from './ui.js';
import { MultiViewRecorder } from './recorder.js';

const DEFAULT_VIEW = {
  haze: 0.6, fixtureLevel: 1, beamLevel: 1, projectorLevel: 1, exposure: 1,
  halos: true, washBeams: false, showBodies: true, crowd: true, houseLights: false, quality: 'medium',
};

class App {
  constructor() {
    this.bridge = getBridge();
    this.canvas = document.getElementById('view');
    this.renderer = new THREE.WebGLRenderer({ canvas: this.canvas, antialias: true, preserveDrawingBuffer: true, powerPreference: 'high-performance' });
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    this.scene = new THREE.Scene();
    this.scene.background = new THREE.Color(0x020203);
    this.shared = createSharedUniforms();
    this.cam = new CameraRig(this.canvas);
    this.projection = new Projection(this.renderer, this.shared);
    this.scene.add(this.projection.coneGroup);
    this.patch = new Patch();
    this.universes = {};
    this.dmxSeen = 0;
    this.dmxStatus = null;
    this.view = { ...DEFAULT_VIEW };
    this.settings = {};
    this.time = 0;
    this.fps = 0;
    this.listeners = new Set();
    this.recorder = new MultiViewRecorder(this);
    this.updateInfo = null; // the newest version found by the update check
  }

  async init() {
    this.settings = (await this.bridge.getSettings()) || {};
    this.appInfo = await this.bridge.appInfo();
    this.view = { ...DEFAULT_VIEW, ...(this.settings.view || {}) };
    this.library = new FixtureLibrary(JSON.parse(await this.bridge.readBundled('fixture-library.json')));
    this.library.loadUser(this.settings.userProfiles || []);
    this.patch.load(this.settings.patch || {});
    this.projection.layout = { ...structuredClone(DEFAULT_LAYOUT), ...(this.settings.layout || {}) };

    // stages: the last file opened, else the copy bundled with the app
    let text = null;
    if (this.settings.stagesPath && this.bridge.isElectron) {
      const r = await this.bridge.readFile(this.settings.stagesPath);
      if (r.ok) text = r.text;
    }
    if (!text) text = await this.bridge.readBundled('previz_stages.json');
    this.loadStagesText(text, this.settings.stagesPath || 'bundled previz_stages.json');

    this.bridge.onDmx((u) => {
      for (const [k, v] of Object.entries(u)) this.universes[k] = v;
      this.dmxSeen = performance.now();
    });
    this.bridge.onDmxStatus((s) => { this.dmxStatus = s; this.emit('dmx-status'); });
    this.dmxStatus = await this.bridge.dmxConfig(this.settings.dmx || { artnet: true, sacn: true, artnetOffset: 1 });
    this.bridge.onMenu((cmd) => this.menu(cmd));
    this.bridge.syphon.onFrame((frame) => this.projection.source.pushFrame(frame));
    this.bridge.onUpdateStatus?.((u) => { this.updateInfo = u; this.emit('update'); });

    buildPanels(this);
    this.projection.source.useGrid(this.projection.layout, this.projection.projectors.map((p) => p.name));
    window.addEventListener('resize', () => this.resize());
    this.resize();
    this.last = performance.now();
    this.renderer.setAnimationLoop(() => this.frame());
  }

  loadStagesText(text, path) {
    const data = normaliseStages(JSON.parse(text));
    this.stages = data.stages;
    this.stagesReport = data.report;
    this.stagesPath = path;
    const key = this.stages.some((s) => s.key === this.settings.lastStage) ? this.settings.lastStage : this.stages[0].key;
    this.setStage(key);
  }

  setStage(key) {
    const stage = this.stages.find((s) => s.key === key);
    if (!stage) return;
    if (this.built) { this.scene.remove(this.built.root); disposeTree(this.built.root); }
    if (this.rig) { this.scene.remove(this.rig.root); this.rig.dispose(); }
    this.stage = stage;
    this.built = buildStage(stage, this.shared, { crowdCount: this.view.quality === 'low' ? 45 : 90 });
    this.scene.add(this.built.root);
    const added = this.patch.autoPatch(stage.fixtures, this.library);
    this.rig = new FixtureRig(stage, this.built, this.library, this.patch);
    this.scene.add(this.rig.root);
    this.projection.setStage(stage, this.built, (this.settings.projectors || {})[key] || []);
    if (this.projection.source.kind === 'grid') this.projection.source.useGrid(this.projection.layout, this.projection.projectors.map((p) => p.name));
    this.cam.setStage(stage, this.built);
    this.cam.preset('foh');
    this.applyView();
    this.settings.lastStage = key;
    this.joinUniverses();
    this.save();
    if (added.length) this.toast(`Patched ${added.length} new fixture${added.length > 1 ? 's' : ''} at the next free addresses (check the Patch tab).`);
    this.emit('stage');
  }

  joinUniverses() {
    const us = this.patch.universes(this.stage.fixtures.map((f) => f.id));
    this.bridge.dmxJoin(us.length ? us : [1]);
  }

  applyView() {
    const v = this.view;
    this.renderer.toneMappingExposure = v.exposure;
    this.shared.uAmbient.value.setScalar(v.houseLights ? 0.35 : 0.012);
    if (this.built) this.built.crowd.visible = v.crowd;
    const ratio = { low: 0.7, medium: 1, high: Math.min(2, window.devicePixelRatio || 1) }[v.quality] || 1;
    if (!this.recorder.active) this.renderer.setPixelRatio(ratio); // the recorder holds its own size
    this.resize();
  }

  resize() {
    const w = this.canvas.clientWidth, h = this.canvas.clientHeight;
    if (!w || !h) return;
    if (!this.recorder.active) this.renderer.setSize(w, h, false);
    this.cam.resize(w, h);
  }

  frame() {
    const now = performance.now();
    const dt = Math.min(0.1, (now - this.last) / 1000);
    this.last = now;
    this.time += dt;
    // frames counted over each half second (a per-frame average reacts too slowly when frames are slow)
    this._fpsN = (this._fpsN || 0) + 1;
    if (!this._fpsT) this._fpsT = now;
    if (now - this._fpsT >= 500) { this.fps = (this._fpsN * 1000) / (now - this._fpsT); this._fpsN = 0; this._fpsT = now; }
    this.cam.update(dt);
    this.rig.applyDmx(this.universes, this.time, dt);
    this.rig.update(this.view, this.shared, this.cam.camera);
    this.projection.update(this.view);
    this.shared.uTime.value = this.time;
    if (this.recorder.active) this.recorder.renderViews();
    else this.renderer.render(this.scene, this.cam.camera);
    if ((this._labelTick = (this._labelTick || 0) + 1) % 10 === 0) this.emit('tick');
  }

  emit(evt) { for (const fn of this.listeners) fn(evt); }
  on(fn) { this.listeners.add(fn); }

  dmxLive() { return performance.now() - this.dmxSeen < 2000; }

  // ---- persistence
  save() {
    clearTimeout(this._saveT);
    this._saveT = setTimeout(() => {
      this.settings.patch = this.patch.toJSON();
      this.settings.userProfiles = this.library.userProfiles();
      this.settings.layout = this.projection.layout;
      this.settings.projectors = { ...(this.settings.projectors || {}), [this.stage.key]: this.projection.overrides() };
      this.settings.view = this.view;
      this.bridge.setSettings(this.settings);
    }, 300);
  }

  showJSON() {
    return JSON.stringify({
      format: 'twin-wave-previz-show', version: 1, saved: new Date().toISOString(),
      stage: this.stage.key, patch: this.patch.toJSON(), userProfiles: this.library.userProfiles(),
      layout: this.projection.layout, projectors: { ...(this.settings.projectors || {}), [this.stage.key]: this.projection.overrides() },
      view: this.view, dmx: this.settings.dmx || null, camera: this.cam.state(),
    }, null, 2);
  }

  loadShow(text) {
    const s = JSON.parse(text);
    if (s.format !== 'twin-wave-previz-show') throw new Error('Not a Twin Wave Previz show file.');
    this.patch.load(s.patch);
    this.library.loadUser(s.userProfiles || []);
    if (s.layout) this.projection.layout = s.layout;
    this.settings.projectors = s.projectors || {};
    this.view = { ...DEFAULT_VIEW, ...(s.view || {}) };
    if (s.dmx) { this.settings.dmx = s.dmx; this.bridge.dmxConfig(s.dmx); }
    this.setStage(s.stage && this.stages.some((x) => x.key === s.stage) ? s.stage : this.stage.key);
  }

  async menu(cmd) {
    try {
      if (cmd === 'open-stages') {
        const r = await this.bridge.openJSON('Open stages file (previz_stages.json)');
        if (!r) return;
        this.loadStagesText(r.text, r.path);
        this.settings.stagesPath = r.path;
        this.save();
        this.toast(`Loaded ${this.stages.length} stages.`);
      } else if (cmd === 'open-show') {
        const r = await this.bridge.openJSON('Open show');
        if (r) { this.loadShow(r.text); this.toast('Show loaded.'); }
      } else if (cmd === 'save-show') {
        const p = await this.bridge.saveText('Save show', `${this.stage.key}.twpshow.json`, this.showJSON());
        if (p) this.toast(`Saved ${p}`);
      } else if (cmd === 'export-masks') {
        await this.exportMasks();
      } else if (cmd === 'screenshot') {
        const blob = await new Promise((res) => this.canvas.toBlob(res, 'image/png'));
        const p = await this.bridge.saveBinary('Save screenshot', `${this.stage.key}.png`, new Uint8Array(await blob.arrayBuffer()));
        if (p) this.toast(`Saved ${p}`);
      } else if (cmd === 'toggle-panels') {
        document.body.classList.toggle('nopanel');
        this.resize();
      }
    } catch (e) {
      this.toast(e.message, true);
    }
  }

  async exportMasks() {
    const masks = this.projection.exportMasks();
    const files = [];
    for (const m of masks) {
      const blob = await new Promise((res) => m.canvas.toBlob(res, 'image/png'));
      files.push({ name: m.name, data: new Uint8Array(await blob.arrayBuffer()) });
    }
    const dir = await this.bridge.saveFilesToFolder('Choose a folder for the projector masks', files);
    if (dir) this.toast(`Saved ${files.length} masks to ${dir}`);
  }

  // ---- recording: three views, each to its own file, with the song from a Mac audio input
  async startRecording(opts) {
    try {
      await this.recorder.start(opts);
    } catch (e) {
      this.toast(`Could not start recording: ${e.message}`, true);
    }
  }

  async stopRecording() {
    const r = await this.recorder.stop();
    if (!r) return;
    const bad = r.files.filter((f) => f.error || !f.bytes);
    if (bad.length) this.toast(`Recording problem: ${bad.map((f) => `${f.name}: ${f.error || 'empty'}`).join('; ')}`, true);
    else this.toast(`Saved 3 videos (${Math.round(r.seconds)} s) to ${r.folder}`);
    this.lastRecording = r;
    this.emit('recorded');
  }

  toast(msg, bad) {
    const t = document.getElementById('toast');
    t.textContent = msg;
    t.style.borderColor = bad ? '#a02040' : '';
    t.classList.add('show');
    clearTimeout(this._toastT);
    this._toastT = setTimeout(() => t.classList.remove('show'), bad ? 6000 : 3500);
  }
}

function disposeTree(root) {
  root.traverse((o) => {
    o.geometry?.dispose?.();
    const mats = Array.isArray(o.material) ? o.material : o.material ? [o.material] : [];
    mats.forEach((m) => m.dispose?.());
  });
}

const app = new App();
window.app = app;
app.init().catch((e) => {
  console.error(e);
  document.body.insertAdjacentHTML('beforeend', `<div style="position:fixed;inset:60px;background:#200;padding:20px;border:1px solid #a33;white-space:pre-wrap">Twin Wave Previz could not start:\n${e.stack || e}</div>`);
});
