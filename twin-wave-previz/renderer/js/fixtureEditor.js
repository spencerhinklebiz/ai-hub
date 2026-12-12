// Fixture editor: pick any fixture in the view and move it or re-aim it, by clicking or with the keyboard.
// Edits are saved per stage (settings.fixtureEdits[stageKey][fixtureId] = { pos, aim | a, b }) and laid
// over the stage design every time the stage is built, so the design file itself never changes.
//
// In the view: click a fixture to pick it. Then:
//   Move  → click where it goes (a bar, post, fabric, the riser or the floor)
//   Aim   → click what it points at (tubes: where the far end points)
//   arrows → pan / tilt the aim (0.5°, Shift 5°)          ⌥ arrows → move right/left, up/down (1″, Shift 6″)
//   , .   → move downstage / upstage                       Delete → put this fixture back as designed
//   Esc   → done
import * as THREE from 'three';
import { toStage } from './util.js';

const IN = 0.0254;
const r4 = (v) => Math.round(v * 10000) / 10000;
const round = (p) => p && p.map(r4);

export class FixtureEditor {
  constructor(app) {
    this.app = app;
    this.on = false;
    this.mode = 'pick';      // pick | move | aim
    this.id = null;
  }

  // ---- stored edits
  _all() { return (this.app.settings.fixtureEdits ||= {}); }
  edits(stageKey) { return this._all()[stageKey] || {}; }
  count(stageKey) { return Object.keys(this.edits(stageKey)).length; }
  isEdited(id) { return !!this.edits(this.app.stage.key)[id]; }

  // lay the saved edits over a list of fixture definitions
  apply(stageKey, fixtures) {
    const ed = this.edits(stageKey);
    return fixtures.map((f) => (ed[f.id] ? { ...f, ...ed[f.id], edited: true } : f));
  }

  _set(id, change) {
    const k = this.app.stage.key;
    const all = this._all();
    all[k] = { ...(all[k] || {}), [id]: { ...((all[k] || {})[id] || {}), ...change } };
    this.app.refreshFixtures();
    this.app.rig.select(id);
    this._hint();
  }

  reset(id) {
    const all = this._all();
    const k = this.app.stage.key;
    if (!all[k]?.[id]) return;
    delete all[k][id];
    if (!Object.keys(all[k]).length) delete all[k];
    this.app.refreshFixtures();
    if (this.on) { this.app.rig.select(id); this._hint(); }
  }

  resetStage() {
    delete this._all()[this.app.stage.key];
    this.app.refreshFixtures();
    if (this.on) this._hint();
  }

  // ---- the mode
  start(id = null) {
    this.app.cancelPlacing();
    this.app.stopSteering();
    this.on = true;
    this.mode = 'pick';
    this.id = id || this.app.rig.selected || null;
    if (this.id) this.app.rig.select(this.id);
    document.body.classList.add('editing');
    document.getElementById('editBar').hidden = false;
    this._hint();
    this.app.emit('fixtures');
  }

  stop() {
    if (!this.on) return;
    this.on = false;
    this.mode = 'pick';
    document.body.classList.remove('editing');
    document.getElementById('editBar').hidden = true;
    this.app.save();
    this.app.emit('fixtures');
  }

  setMode(m) {
    if (!this.id) { this.app.toast('Click a fixture first.'); return; }
    if (m === 'aim' && this._def()?.family === 'beam') { this.app.toast('Moving heads aim from Lightkey (pan and tilt): you can only move them.'); return; }
    this.mode = this.mode === m ? 'pick' : m;
    this._hint();
  }

  _def() { return this.id ? this.app.stage.fixtures.find((f) => f.id === this.id) : null; }

  _hint() {
    const bar = document.getElementById('editBar');
    if (!bar) return;
    const f = this._def();
    const span = bar.querySelector('span');
    for (const [b, m] of [['editMove', 'move'], ['editAim', 'aim']]) bar.querySelector(`#${b}`).classList.toggle('on', this.mode === m);
    bar.querySelector('#editAim').disabled = !f || f.family === 'beam';
    bar.querySelector('#editMove').disabled = !f;
    bar.querySelector('#editReset').disabled = !f || !this.isEdited(f.id);
    if (!f) { span.textContent = 'Editing fixtures: click a fixture in the view (or its name in the Patch tab).'; return; }
    const ft = (m) => {
      const a = Math.abs(Math.round(m / IN));
      return `${Math.floor(a / 12)}′${a % 12}″`;
    };
    const p = f.pos;
    // from the DJ's spot: left/right of centre, up/downstage of the DJ, height off the floor
    const dy = p[1] - this.app.stage.djY;
    const where = `${f.id}${f.edited ? ' (edited)' : ''}: ${ft(p[0])} ${p[0] < 0 ? 'left' : 'right'} · ${ft(dy)} ${dy < 0 ? 'in front of' : 'behind'} the DJ · ${ft(p[2])} up`;
    const aim = this._dir(f);
    const angles = aim ? ` · pan ${Math.round(THREE.MathUtils.radToDeg(Math.atan2(aim.x, aim.y)))}° tilt ${Math.round(THREE.MathUtils.radToDeg(Math.asin(THREE.MathUtils.clamp(aim.z, -1, 1))))}°` : '';
    const how = this.mode === 'move' ? 'Click where it goes.'
      : this.mode === 'aim' ? (f.a ? 'Click where the far end points.' : 'Click what it points at.')
        : `Arrows ${f.family === 'beam' ? '—' : 'aim'} · ⌥ arrows move · , . down/upstage · Delete resets · Esc done`;
    span.textContent = `${where}${angles}. ${how}`;
  }

  // the fixture's aim direction in stage coordinates (a Vector3 with x right, y upstage, z up), or null
  _dir(f) {
    if (f.a && f.b) return new THREE.Vector3(f.b[0] - f.a[0], f.b[1] - f.a[1], f.b[2] - f.a[2]).normalize();
    if (f.family === 'beam') return null;
    const it = this.app.rig.items.find((x) => x.def.id === f.id);
    if (f.aim) return new THREE.Vector3(f.aim[0] - f.pos[0], f.aim[1] - f.pos[1], f.aim[2] - f.pos[2]).normalize();
    if (!it) return null;
    const d = toStage(it.pos.clone().add(it.restDir));
    return new THREE.Vector3(d[0] - f.pos[0], d[1] - f.pos[1], d[2] - f.pos[2]).normalize();
  }

  // ---- clicks in the view
  click(e) {
    if (this.mode === 'pick') {
      const id = this.pickFixture(e);
      if (id) { this.id = id; this.app.rig.select(id); this._hint(); this.app.emit('fixtures'); }
      return;
    }
    const f = this._def();
    const hit = this.app._pick(e);
    if (!f || !hit) return;
    if (this.mode === 'move') {
      const p = toStage(hit.point.clone().addScaledVector(hit.normal, f.family === 'beam' ? 0.01 : 0.06));
      this._moveTo(f, p);
    } else {
      const t = toStage(hit.point);
      if (f.a && f.b) {
        const mid = f.a.map((v, i) => (v + f.b[i]) / 2);
        const d = new THREE.Vector3(t[0] - mid[0], t[1] - mid[1], t[2] - mid[2]);
        if (d.lengthSq() < 1e-6) return;
        this._setTube(f, mid, d.normalize());
      } else this._set(f.id, { aim: round(t) });
    }
    this.mode = 'pick';
    this._hint();
  }

  // the fixture under the pointer: a body hit first, otherwise the nearest fixture within 24 px on screen
  pickFixture(e) {
    const app = this.app;
    const r = app.canvas.getBoundingClientRect();
    const ndc = new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
    app.raycaster.setFromCamera(ndc, app.cam.camera);
    const owner = new Map();
    for (const it of app.rig.items) it.body?.group.traverse((o) => owner.set(o, it.def.id));
    const hits = app.raycaster.intersectObjects(app.rig.items.map((it) => it.body?.group).filter(Boolean), true);
    if (hits.length) return owner.get(hits[0].object);
    let best = null;
    let bestD = 24;
    const v = new THREE.Vector3();
    for (const it of app.rig.items) {
      v.copy(it.head).project(app.cam.camera);
      if (v.z > 1) continue;
      const x = (v.x + 1) / 2 * r.width;
      const y = (1 - v.y) / 2 * r.height;
      const d = Math.hypot(x - (e.clientX - r.left), y - (e.clientY - r.top));
      if (d < bestD) { bestD = d; best = it.def.id; }
    }
    return best;
  }

  _moveTo(f, p) {
    const d = [p[0] - f.pos[0], p[1] - f.pos[1], p[2] - f.pos[2]];
    const change = { pos: round(p) };
    if (f.a && f.b) { change.a = round(f.a.map((v, i) => v + d[i])); change.b = round(f.b.map((v, i) => v + d[i])); }
    // a fixed fixture keeps pointing the same way when it moves
    else if (f.aim) change.aim = round(f.aim.map((v, i) => v + d[i]));
    else if (f.family !== 'beam') {
      const dir = this._dir(f);
      if (dir) change.aim = round([p[0] + dir.x * 5, p[1] + dir.y * 5, p[2] + dir.z * 5]);
    }
    this._set(f.id, change);
  }

  _setTube(f, mid, dir) {
    const half = Math.hypot(...f.b.map((v, i) => v - f.a[i])) / 2;
    const a = [mid[0] - dir.x * half, mid[1] - dir.y * half, mid[2] - dir.z * half];
    const b = [mid[0] + dir.x * half, mid[1] + dir.y * half, mid[2] + dir.z * half];
    this._set(f.id, { pos: round(mid), a: round(a), b: round(b) });
  }

  // ---- the keyboard (capture phase, so the camera doesn't walk while the arrows edit)
  key(e) {
    if (!this.on || e.target.closest?.('input, select, textarea')) return false;
    if (e.key === 'Escape' || (e.key === 'Enter' && this.mode === 'pick')) {
      if (this.mode !== 'pick') { this.mode = 'pick'; this._hint(); } else this.stop();
      return true;
    }
    const f = this._def();
    if (!f) return false;
    const big = e.shiftKey;
    const step = (big ? 6 : 1) * IN;
    const ang = THREE.MathUtils.degToRad(big ? 5 : 0.5);
    const mv = (dx, dy, dz) => this._moveTo(f, [f.pos[0] + dx, f.pos[1] + dy, f.pos[2] + dz]);
    const turn = (dPan, dTilt) => {
      const d = this._dir(f);
      if (!d) return;
      let pan = Math.atan2(d.x, d.y) + dPan;
      let tilt = Math.asin(THREE.MathUtils.clamp(d.z, -1, 1)) + dTilt;
      tilt = THREE.MathUtils.clamp(tilt, -Math.PI / 2 + 0.001, Math.PI / 2 - 0.001);
      const nd = new THREE.Vector3(Math.sin(pan) * Math.cos(tilt), Math.cos(pan) * Math.cos(tilt), Math.sin(tilt));
      if (f.a && f.b) { this._setTube(f, f.pos, nd); return; }
      const L = f.aim ? Math.max(1, Math.hypot(...f.aim.map((v, i) => v - f.pos[i]))) : 5;
      this._set(f.id, { aim: round([f.pos[0] + nd.x * L, f.pos[1] + nd.y * L, f.pos[2] + nd.z * L]) });
    };
    switch (e.key) {
      case 'ArrowLeft': if (e.altKey) mv(-step, 0, 0); else turn(-ang, 0); break;
      case 'ArrowRight': if (e.altKey) mv(step, 0, 0); else turn(ang, 0); break;
      case 'ArrowUp': if (e.altKey) mv(0, 0, step); else turn(0, ang); break;
      case 'ArrowDown': if (e.altKey) mv(0, 0, -step); else turn(0, -ang); break;
      case ',': case '<': mv(0, -step, 0); break;
      case '.': case '>': mv(0, step, 0); break;
      case 'Delete': case 'Backspace': this.reset(f.id); break;
      default: return false;
    }
    return true;
  }

  bind() {
    const app = this.app;
    let down = null;
    app.canvas.addEventListener('pointerdown', (e) => { down = { x: e.clientX, y: e.clientY }; });
    app.canvas.addEventListener('pointerup', (e) => {
      if (!this.on || !down || app.placing) return;
      if (Math.hypot(e.clientX - down.x, e.clientY - down.y) > 5) return; // a drag looks around
      this.click(e);
    });
    window.addEventListener('keydown', (e) => {
      if (this.key(e)) { e.preventDefault(); e.stopImmediatePropagation(); }
    }, true);
    const bar = document.getElementById('editBar');
    bar.querySelector('#editMove').addEventListener('click', () => this.setMode('move'));
    bar.querySelector('#editAim').addEventListener('click', () => this.setMode('aim'));
    bar.querySelector('#editReset').addEventListener('click', () => this.id && this.reset(this.id));
    bar.querySelector('#editDone').addEventListener('click', () => this.stop());
  }
}

