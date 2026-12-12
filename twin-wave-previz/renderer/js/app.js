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
import { FixtureEditor } from './fixtureEditor.js';
import { Shadows } from './shadows.js';
import { LookPlayer, lookById } from './looks.js';
import { PhoneLink } from './phone.js';
import { Background } from './backgrounds.js';
import { LightkeyLink } from './lkLink.js';
import { KIND_FOR_FAMILY, FAMILY_LABEL } from './lightkey.js';
import { toStage, NAMED } from './util.js';

const DEFAULT_VIEW = {
  haze: 0.6, fixtureLevel: 1, beamLevel: 1, projectorLevel: 1, exposure: 1,
  halos: true, washBeams: false, showBodies: true, crowd: true, houseLights: false, quality: 'medium', shadows: true,
  djGlow: 0.15,                       // the DJ figure's own glow (was always full white before 0.3.3)
  booth: 'classic',                   // DJ table design (booths.js)
  background: 'none', bgLevel: 1,     // surroundings and their moonlight
  bgPhoto: null, bgPhotoLevel: 0.35,  // a 360° photo backdrop (file path) and its brightness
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
    this.shadows = new Shadows(this.renderer, this.shared);
    this.looks = new LookPlayer(this);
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
    this.lk = new LightkeyLink(this);
    this.placing = null; // { name, family, step, def } while a Lightkey fixture is being placed
    this.raycaster = new THREE.Raycaster();
    this.updateInfo = null; // the newest version found by the update check
    this.bg = new Background(this.scene, this.shared);
    this.editor = new FixtureEditor(this); // moving and aiming fixtures by hand
    this.phone = new PhoneLink(this);      // the QR-code link to a phone (AR snapshot and live look)
  }

  async init() {
    this.settings = (await this.bridge.getSettings()) || {};
    this.appInfo = await this.bridge.appInfo();
    this.view = { ...DEFAULT_VIEW, ...(this.settings.view || {}) };
    this.library = new FixtureLibrary(JSON.parse(await this.bridge.readBundled('fixture-library.json')));
    this.library.loadUser(this.settings.userProfiles || []);
    this.patch.load(this.settings.patch || {}, this.settings.patchByStage || {});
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
    this._bindPlacing();
    this.editor.bind();
    this.phone.bind();
    if (this.settings.phoneOn) this.phone.start();
    this.resize();
    this.last = performance.now();
    this.renderer.setAnimationLoop(() => this.frame());
    if (this.view.bgPhoto) this._restorePhoto();
  }

  loadStagesText(text, path) {
    const data = normaliseStages(JSON.parse(text));
    this.stages = data.stages;
    this.stagesReport = data.report;
    this.stagesPath = path;
    const key = this.stages.some((s) => s.key === this.settings.lastStage) ? this.settings.lastStage : this.stages[0].key;
    this.setStage(key);
  }

  // the round bloom on the scrim, in this stage's radial colours when it has them
  useBloom() {
    const pj = this.projection;
    const cue = (this.stage.cue && this.stage.cue.proj) || {};
    const cols = cue.pattern === 'radial' && cue.cols ? cue.cols.map((n) => NAMED[n] || n) : null;
    pj.source.useBloom(pj.layout, pj.projectors, cols);
  }

  setStage(key) {
    const stage = this.stages.find((s) => s.key === key);
    if (!stage) return;
    this.cancelPlacing();
    this.editor.stop();
    if (this.built) { this.scene.remove(this.built.root); disposeTree(this.built.root); }
    this.stage = stage;
    stage.baseFixtures ||= stage.fixtures.slice();
    this.built = buildStage(stage, this.shared, { crowdCount: this.view.quality === 'low' ? 45 : 90, booth: this.view.booth });
    this.scene.add(this.built.root);
    this.bg.build(this.view.background, this.built, { low: this.view.quality === 'low' });
    this._mergePlaced();
    // with a Lightkey show, each stage keeps its own pairings
    this.patch.scope = this.lk.fixtures.length ? key : null;
    let note = '';
    if (this.lk.fixtures.length) {
      const n = this.lk.fillNew(stage);
      if (n) note = `Linked ${n} fixture${n > 1 ? 's' : ''} on this stage to your Lightkey patch (check the Patch tab).`;
    } else {
      const added = this.patch.autoPatch(stage.fixtures, this.library);
      if (added.length) note = `Patched ${added.length} new fixture${added.length > 1 ? 's' : ''} at the next free addresses (check the Patch tab).`;
    }
    this._buildRig();
    this.projection.setStage(stage, this.built, (this.settings.projectors || {})[key] || []);
    this.shadows.setStage(this.built, { crowd: this.view.crowd });
    if (this.projection.source.kind === 'grid') this.projection.source.useGrid(this.projection.layout, this.projection.projectors.map((p) => p.name));
    else if (this.projection.source.kind === 'bloom') this.useBloom();
    if (!this.cam.setStage(stage, this.built)) this.cam.preset('foh');
    this.applyView();
    this.settings.lastStage = key;
    this.joinUniverses();
    this.save();
    if (note) this.toast(note);
    this.phone.sendInfo();
    this.emit('stage');
  }

  // the stage design's fixtures plus any Lightkey fixtures placed on this stage by hand,
  // with the moves and aims made in the fixture editor laid over them
  _mergePlaced() {
    const placed = this.lk.placed(this.stage.key).map((p) => ({ ...p, group: 'placed', sail: null }));
    this.stage.fixtures = this.editor.apply(this.stage.key, [...this.stage.baseFixtures, ...placed]);
  }

  _buildRig() {
    const sel = this.rig?.selected;
    if (this.rig) { this.scene.remove(this.rig.root); this.rig.dispose(); }
    this.rig = new FixtureRig(this.stage, this.built, this.library, this.patch);
    this.scene.add(this.rig.root);
    if (sel && this.stage.fixtures.some((f) => f.id === sel)) this.rig.select(sel);
  }

  // after the patch or the placed fixtures change
  refreshFixtures() {
    this._mergePlaced();
    this._buildRig();
    this.joinUniverses();
    this.save();
    this.emit('fixtures');
  }

  // ---- Lightkey
  async importLightkey() {
    const file = await this.bridge.openFile('Import from Lightkey (.lightkeyproj show, or the fixture export .tsv/.csv)', ['lightkeyproj', 'tsv', 'csv', 'txt']);
    if (!file) return;
    const first = !this.lk.fixtures.length;
    if (first && !confirm('Use your Lightkey addresses on every stage? This replaces the draft patch. Stage fixtures with no Lightkey fixture to follow stay dark; you can change any pairing in the Patch tab.')) return;
    try {
      const r = this.lk.importFile(file.name, file.data);
      this.patch.scope = this.stage.key;
      let msg;
      if (first) {
        const a = this.lk.applyToAll(this.stages, { keep: false });
        msg = `Imported ${r.count} fixtures and ${r.types} fixture types from ${file.name}. Paired ${a.linked} stage fixtures across ${this.stages.length} stages.`;
      } else {
        const f = this.lk.refreshLinks();
        this.lk.applyToAll(this.stages, { keep: true });
        msg = `Imported ${file.name} again: ${f.followed} fixtures follow their Lightkey address${f.gone ? `, ${f.gone} went dark (no longer in Lightkey)` : ''}.`;
      }
      if (r.draftTypes) msg += ` ${r.draftTypes} fixture type${r.draftTypes > 1 ? 's use' : ' uses'} a draft channel layout (the export has none): import the .lightkeyproj show for the real one.`;
      this.refreshFixtures();
      this.toast(msg);
    } catch (e) {
      this.toast(`Lightkey import: ${e.message}`, true);
    }
  }

  // ---- placing a Lightkey fixture on the stage: click where it goes, then where it points
  startPlacing(name) {
    this.stopSteering();
    this.editor.stop();
    const f = this.lk.fixture(name);
    if (!f) return;
    this.placing = { name, family: f.family, step: 'pos', a: null };
    document.body.classList.add('placing');
    this._placeHint();
  }

  cancelPlacing() {
    if (!this.placing) return;
    this.placing = null;
    document.body.classList.remove('placing');
    const b = document.getElementById('placeBanner');
    if (b) b.hidden = true;
  }

  // ---- steering a projector with the keyboard
  // Arrows aim (pan, tilt). Option + arrows move it (right/left, up/down). , and . move it
  // downstage/upstage. [ and ] roll. Shift makes every step bigger. Esc or Enter: done.
  startSteering(i) {
    const p = this.projection.projectors[i];
    if (!p) return;
    this.cancelPlacing();
    this.editor.stop();
    this.steering = { i };
    const b = document.getElementById('placeBanner');
    b.querySelector('button').textContent = 'Done';
    b.hidden = false;
    this._steerHint();
  }

  stopSteering() {
    if (!this.steering) return;
    this.steering = null;
    const b = document.getElementById('placeBanner');
    b.hidden = true;
    b.querySelector('button').textContent = 'Cancel';
    this.save();
    this.emit('projectors');
  }

  _steerHint() {
    const s = this.steering;
    const p = s && this.projection.projectors[s.i];
    if (!p) return;
    const st = p.steer;
    const inch = (m) => `${m >= 0 ? '+' : '−'}${Math.abs(m / 0.0254).toFixed(0)}″`;
    const deg = (v) => `${v >= 0 ? '+' : '−'}${Math.abs(v).toFixed(2)}°`;
    document.querySelector('#placeBanner span').textContent =
      `Steering ${p.name.split(' · ')[0]}: right ${inch(st.x)} · up ${inch(st.y)} · upstage ${inch(st.z)} · pan ${deg(st.pan)} · tilt ${deg(st.tilt)} · roll ${deg(st.roll)}. ` +
      'Arrows aim · ⌥ arrows move · , . down/upstage · [ ] roll · Shift = bigger steps';
  }

  _bindSteering() {
    // capture phase, so the camera doesn't walk while the arrows steer
    window.addEventListener('keydown', (e) => {
      if (!this.steering || e.target.closest?.('input, select, textarea')) return;
      const i = this.steering.i;
      const st = this.projection.projectors[i]?.steer;
      if (!st) return;
      const big = e.shiftKey;
      const a = big ? 1 : 0.1;              // degrees
      const m = (big ? 6 : 1) * 0.0254;     // 1″ or 6″
      const move = e.altKey;
      const ch = {};
      switch (e.key) {
        case 'ArrowLeft': if (move) ch.x = st.x - m; else ch.pan = st.pan - a; break;
        case 'ArrowRight': if (move) ch.x = st.x + m; else ch.pan = st.pan + a; break;
        case 'ArrowUp': if (move) ch.y = st.y + m; else ch.tilt = st.tilt + a; break;
        case 'ArrowDown': if (move) ch.y = st.y - m; else ch.tilt = st.tilt - a; break;
        case ',': case '<': ch.z = st.z - m; break;
        case '.': case '>': ch.z = st.z + m; break;
        case '[': case '{': ch.roll = st.roll - a; break;
        case ']': case '}': ch.roll = st.roll + a; break;
        case 'Escape': case 'Enter': e.preventDefault(); e.stopImmediatePropagation(); this.stopSteering(); return;
        default: return;
      }
      e.preventDefault();
      e.stopImmediatePropagation();
      for (const k of Object.keys(ch)) ch[k] = Math.round(ch[k] * 10000) / 10000;
      this.projection.steer(i, ch);
      this._steerHint();
      clearTimeout(this._steerSave);
      this._steerSave = setTimeout(() => this.save(), 500);
    }, true);
  }

  // Put the viewer's camera where the projector is, looking where it looks.
  lookThroughProjector(i) {
    const p = this.projection.projectors[i];
    if (!p) return;
    const d = new THREE.Vector3();
    p.cam.getWorldDirection(d);
    this.cam.setMode('fly');
    this.cam._jump(p.pos.clone(), p.pos.clone().add(d));
    this.emit('camera');
  }

  _placeHint() {
    const p = this.placing;
    const b = document.getElementById('placeBanner');
    if (!b || !p) return;
    const what = `${p.name} (${FAMILY_LABEL[p.family] || p.family})`;
    const tube = p.family === 'tube4' || p.family === 'tube8';
    const text = p.step === 'pos'
      ? `Click where ${what} goes: on a bar, post, the riser or the floor.${tube ? ' This is one end of the tube.' : ''}`
      : tube ? `Click toward where the other end of ${p.name} goes.` : `Click the point ${p.name} aims at.`;
    b.querySelector('span').textContent = text;
    b.hidden = false;
  }

  _bindPlacing() {
    let down = null;
    this.canvas.addEventListener('pointerdown', (e) => { down = { x: e.clientX, y: e.clientY }; });
    this.canvas.addEventListener('pointerup', (e) => {
      if (!this.placing || !down) return;
      if (Math.hypot(e.clientX - down.x, e.clientY - down.y) > 5) return; // a drag looks around
      const hit = this._pick(e);
      if (hit) this._placeClick(hit);
    });
    window.addEventListener('keydown', (e) => { if (e.key === 'Escape' && this.placing) { this.cancelPlacing(); this.toast('Placing cancelled.'); } });
    document.getElementById('placeCancel')?.addEventListener('click', () => (this.steering ? this.stopSteering() : this.cancelPlacing()));
    this._bindSteering();
  }

  // first surface under the pointer (structure, fabric, riser, floor); the crowd and fixtures are ignored
  _pick(e) {
    const r = this.canvas.getBoundingClientRect();
    const ndc = new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
    this.raycaster.setFromCamera(ndc, this.cam.camera);
    const skip = new Set();
    for (const o of [this.built.crowd, this.built.people].filter(Boolean)) o.traverse((x) => skip.add(x));
    const hits = this.raycaster.intersectObject(this.built.root, true).filter((h) => h.object.isMesh && !skip.has(h.object) && h.object.visible);
    if (hits.length) {
      const h = hits[0];
      const n = h.face ? h.face.normal.clone().transformDirection(h.object.matrixWorld) : new THREE.Vector3(0, 1, 0);
      if (n.dot(this.raycaster.ray.direction) > 0) n.negate(); // the side facing the camera
      return { point: h.point.clone(), normal: n };
    }
    const floor = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0);
    const pt = new THREE.Vector3();
    return this.raycaster.ray.intersectPlane(floor, pt) ? { point: pt, normal: new THREE.Vector3(0, 1, 0) } : null;
  }

  _placeClick(hit) {
    const p = this.placing;
    const tube = p.family === 'tube4' || p.family === 'tube8';
    const kind = KIND_FOR_FAMILY[p.family] || 'Other';
    if (p.step === 'pos') {
      // sit on the surface: a little out along its normal
      p.pos = hit.point.clone().addScaledVector(hit.normal, p.family === 'beam' ? 0.01 : 0.06);
      if (p.family === 'beam') {
        // moving heads stand upright; Lightkey's pan and tilt aim them
        this._finishPlacing({ id: p.name, lk: p.name, kind, family: p.family, pos: toStage(p.pos), aim: null, a: null, b: null });
        return;
      }
      p.step = 'aim';
      this._placeHint();
      return;
    }
    if (tube) {
      const len = p.family === 'tube8' ? 2.4384 : 1.2192;
      const dir = hit.point.clone().sub(p.pos);
      if (dir.lengthSq() < 1e-6) return;
      const b = p.pos.clone().addScaledVector(dir.normalize(), len);
      const mid = p.pos.clone().add(b).multiplyScalar(0.5);
      this._finishPlacing({ id: p.name, lk: p.name, kind, family: p.family, pos: toStage(mid), a: toStage(p.pos), b: toStage(b), aim: null });
    } else {
      this._finishPlacing({ id: p.name, lk: p.name, kind, family: p.family, pos: toStage(p.pos), aim: toStage(hit.point), a: null, b: null });
    }
  }

  _finishPlacing(def) {
    const name = this.placing.name;
    this.cancelPlacing();
    this.lk.addPlaced(this.stage.key, def);
    delete (this.settings.fixtureEdits?.[this.stage.key] || {})[def.id]; // placed again: the new spot wins
    this.refreshFixtures();
    this.rig.select(def.id);
    this.toast(`Placed ${name} on ${this.stage.title}. It follows Lightkey's ${name}.`);
  }

  removePlaced(id) {
    this.lk.removePlaced(this.stage.key, id);
    this.refreshFixtures();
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
    this.shadows.enabled = v.shadows !== false;
    if (this.built && this.shadows.built === this.built && this._shadowCrowd !== v.crowd) this.shadows.setStage(this.built, { crowd: v.crowd });
    this._shadowCrowd = v.crowd;
    if (this.built?.djWhite) this.built.djWhite.uniforms.uEmissive.value.setScalar(0.95 * v.djGlow);
    this.bg.setLevels(v.bgLevel, v.bgPhotoLevel);
    const ratio = { low: 0.7, medium: 1, high: Math.min(2, window.devicePixelRatio || 1) }[v.quality] || 1;
    if (!this.recorder.active) this.renderer.setPixelRatio(ratio); // the recorder holds its own size
    this.resize();
  }

  // A different DJ table means rebuilding the stage (it blocks light, beams and projection).
  setBooth(id) {
    this.view.booth = id;
    this.save();
    this.setStage(this.stage.key);
  }

  // ---- backgrounds
  setBackground(id) {
    this.view.background = id;
    this.bg.build(id, this.built, { low: this.view.quality === 'low' });
    this.applyView();
    this.save();
    this.emit('background');
  }

  async chooseBackgroundPhoto() {
    const f = await this.bridge.openFile('Choose a 360° photo (2:1 panorama)', ['jpg', 'jpeg', 'png', 'webp'], { kind: 'Images', maxMB: 80 });
    if (!f) return;
    if (!(await this._usePhoto(f))) return;
    this.view.bgPhoto = f.path;
    this.applyView();
    this.save();
    this.emit('background');
  }

  clearBackgroundPhoto() {
    this.bg.setPhoto(null);
    this.view.bgPhoto = null;
    this.applyView();
    this.save();
    this.emit('background');
  }

  async _usePhoto(f) {
    try {
      const ext = (f.name.split('.').pop() || 'jpg').toLowerCase();
      const blob = new Blob([f.data], { type: ext === 'png' ? 'image/png' : ext === 'webp' ? 'image/webp' : 'image/jpeg' });
      const img = await createImageBitmap(blob, { imageOrientation: 'flipY' });
      const tex = new THREE.Texture(img);
      tex.mapping = THREE.EquirectangularReflectionMapping;
      tex.colorSpace = THREE.SRGBColorSpace;
      tex.flipY = false;
      tex.needsUpdate = true;
      this.bg.setPhoto(tex);
      this.bgPhotoName = f.name;
      if (Math.abs(img.width / img.height - 2) > 0.1) this.toast(`${f.name} is ${img.width}×${img.height}. A 360° photo should be twice as wide as it is tall, so this one will look stretched.`);
      return true;
    } catch (e) {
      this.toast(`Could not open that photo: ${e.message}`);
      return false;
    }
  }

  resize() {
    const w = this.canvas.clientWidth, h = this.canvas.clientHeight;
    if (!w || !h) return;
    if (!this.recorder.active) this.renderer.setSize(w, h, false);
    this.cam.resize(w, h);
  }

  frame() {
    // while an AR file is being written, don't draw: the writer needs the main thread
    if (this.phone?.exporter?.busy) { this.last = performance.now(); return; }
    const now = performance.now();
    const dt = Math.min(0.1, (now - this.last) / 1000);
    this.last = now;
    this.time += dt;
    // frames counted over each half second (a per-frame average reacts too slowly when frames are slow)
    this._fpsN = (this._fpsN || 0) + 1;
    if (!this._fpsT) this._fpsT = now;
    if (now - this._fpsT >= 500) { this.fps = (this._fpsN * 1000) / (now - this._fpsT); this._fpsN = 0; this._fpsT = now; }
    this.cam.update(dt);
    // a built-in look, while one plays, stands in for Lightkey's DMX (which keeps arriving underneath)
    this.rig.applyDmx(this.looks.active ? this.looks.update(dt) : this.universes, this.time, dt);
    this.rig.update(this.view, this.shared, this.cam.camera);
    this.shadows.update(this.rig.lights || []);
    this.projection.update(this.view);
    this.shared.uTime.value = this.time;
    this.phone.render();  // the phone's own view, when a phone is watching (drawn before the screen's)
    if (this.recorder.active) this.recorder.renderViews();
    else this.renderer.render(this.scene, this.cam.camera);
    if ((this._labelTick = (this._labelTick || 0) + 1) % 10 === 0) this.emit('tick');
  }

  emit(evt) { for (const fn of this.listeners) fn(evt); }
  on(fn) { this.listeners.add(fn); }

  playLook(id) {
    if (id && lookById(id)) this.looks.play(id); else this.looks.stop();
    this.emit('look');
    this.phone?.sendInfo?.();
  }

  dmxLive() { return performance.now() - this.dmxSeen < 2000; }

  // ---- persistence
  save() {
    clearTimeout(this._saveT);
    this._saveT = setTimeout(() => {
      this.settings.patch = this.patch.toJSON();
      this.settings.patchByStage = this.patch.stagedJSON();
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
      stage: this.stage.key, patch: this.patch.toJSON(), patchByStage: this.patch.stagedJSON(), userProfiles: this.library.userProfiles(),
      layout: this.projection.layout, projectors: { ...(this.settings.projectors || {}), [this.stage.key]: this.projection.overrides() },
      view: this.view, dmx: this.settings.dmx || null, camera: this.cam.state(),
      lightkey: this.settings.lightkey || null, placed: this.settings.placed || {},
      fixtureEdits: this.settings.fixtureEdits || {},
    }, null, 2);
  }

  loadShow(text) {
    const s = JSON.parse(text);
    if (s.format !== 'twin-wave-previz-show') throw new Error('Not a Twin Wave Previz show file.');
    this.patch.load(s.patch, s.patchByStage || {});
    this.library.loadUser(s.userProfiles || []);
    if (s.layout) this.projection.layout = s.layout;
    this.settings.projectors = s.projectors || {};
    this.view = { ...DEFAULT_VIEW, ...(s.view || {}) };
    if (s.dmx) { this.settings.dmx = s.dmx; this.bridge.dmxConfig(s.dmx); }
    this.settings.lightkey = s.lightkey || null;
    this.settings.placed = s.placed || {};
    this.settings.fixtureEdits = s.fixtureEdits || {};
    this.setStage(s.stage && this.stages.some((x) => x.key === s.stage) ? s.stage : this.stage.key);
    this._restorePhoto();
  }

  async _restorePhoto() {
    if (!this.view.bgPhoto) { this.bg.setPhoto(null); this.emit('background'); return; }
    const f = await this.bridge.readBinary(this.view.bgPhoto);
    if (!f || f.error || !f.data) { this.bg.setPhoto(null); this.toast(`Background photo not found: ${this.view.bgPhoto}`); }
    else await this._usePhoto(f);
    this.applyView();
    this.emit('background');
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
      } else if (cmd === 'import-lightkey') {
        await this.importLightkey();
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
