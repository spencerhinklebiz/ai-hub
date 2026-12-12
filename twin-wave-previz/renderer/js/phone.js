// The phone link, on the previz side.
//
// "Walk it in AR": when the phone asks for /stage.usdz, the stage is baked as it looks now
// (arExport.js) and sent back for Apple's AR Quick Look.
//
// "Live look": while a phone is watching, the previz also draws the view from where the phone
// stands and looks (about 15 times a second, at phone shape), and sends it as a JPEG. The phone
// says where it looks either by its motion sensors (turning the phone) or by dragging, and moves
// by jumping to a spot (front, middle, back of the crowd, the sides, behind the DJ) or stepping.

import { LOOKS } from './looks.js';
import * as THREE from 'three';
import { ARExporter } from './arExport.js';
import { toV3 } from './util.js';

const EYE = 1.65;
const ZEE = new THREE.Vector3(0, 0, 1);
const Q1 = new THREE.Quaternion(-Math.sqrt(0.5), 0, 0, Math.sqrt(0.5)); // the camera looks out of the back of the phone

export class PhoneLink {
  constructor(app) {
    this.app = app;
    this.ph = app.bridge.phone || null;
    this.status = { on: false };
    this.qr = null;
    this.live = false;
    this.cam = new THREE.PerspectiveCamera(64, 9 / 16, 0.05, 400);
    this.pos = null;           // where the phone stands (three.js coordinates)
    this.spot = 'front';
    this.look = { mode: 'drag', yaw: 0, pitch: 0, q: null };
    this.offset = 0;           // motion mode: turns the phone's heading so "Face the stage" looks at the DJ
    this.aspect = 9 / 16;
    this.out = document.createElement('canvas');
    this.ctx = this.out.getContext('2d');
    this.busy = false;
    this.lastShot = 0;
    this.fps = 15;
    this.frames = 0;
    this.exporter = new ARExporter(app);
    this.exporting = false;
  }

  get available() { return !!this.ph; }

  bind() {
    if (!this.ph) return;
    this.ph.onStatus((s) => { this.status = s; this.app.emit('phone'); });
    this.ph.onLive((on) => { this.live = on; if (on && !this.pos) this.goSpot('front'); this.app.emit('phone'); });
    this.ph.onPose((p) => this.pose(p));
    this.ph.onExport((id, look) => this._export(id, look));
    this.ph.status().then((s) => { this.status = s; });
  }

  async start() {
    if (!this.ph) return;
    this.status = await this.ph.start();
    this.qr = this.status.url ? await this.ph.qr(this.status.url) : null;
    this.sendInfo();
    this.app.settings.phoneOn = !!this.status.on;
    this.app.save();
    this.app.emit('phone');
  }

  async stop() {
    if (!this.ph) return;
    this.status = await this.ph.stop();
    this.qr = null;
    this.live = false;
    this.app.settings.phoneOn = false;
    this.app.save();
    this.app.emit('phone');
  }

  sendInfo() {
    if (!this.ph || !this.app.stage) return;
    this.ph.setInfo({ title: this.app.stage.title, key: this.app.stage.key, spots: Object.keys(this.spots()),
      looks: LOOKS.map((l) => ({ id: l.id, label: l.label })), look: this.app.looks.look?.id || null });
    if (this.pos) this.goSpot(this.spot);  // keep the same spot on the new stage
  }

  // places to stand, in stage coordinates
  spots() {
    const st = this.app.stage;
    const r = st.riser;
    const front = r.cy - r.d / 2 - 1.4;
    const d = st.crowd ? st.crowd.d : 16;
    const w = st.crowd ? st.crowd.w : 16;
    const mid = front - d / 2;
    if (st.crowd && st.crowd.round) {
      // in the round: front, middle and back run out from the DJ toward the audience side of the
      // booth; left and right are the crowd's sides, level with the DJ
      const k = st.crowd.keep[1], edge = r.cy - d / 2;
      return {
        front: { at: [0, r.cy - k - 1], look: 'dj' },
        middle: { at: [0, (r.cy - k + edge) / 2], look: 'dj' },
        back: { at: [0, edge + 1], look: 'dj' },
        left: { at: [-w / 2 + 1.5, r.cy], look: 'dj' },
        right: { at: [w / 2 - 1.5, r.cy], look: 'dj' },
        dj: { at: [0.9, r.cy + r.d / 2 - 0.2], z: r.h, look: 'crowd' },
      };
    }
    return {
      front: { at: [0, front - 1.2], look: 'dj' },
      middle: { at: [0, mid], look: 'dj' },
      back: { at: [0, front - d + 1], look: 'dj' },
      left: { at: [-w / 2 + 1.5, mid + d / 6], look: 'dj' },
      right: { at: [w / 2 - 1.5, mid + d / 6], look: 'dj' },
      dj: { at: [0.9, Math.min(st.djY + 1.0, r.cy + r.d / 2 - 0.2)], z: r.h, look: 'crowd' }, // just behind the DJ's shoulder
    };
  }

  goSpot(name) {
    const s = this.spots()[name] || this.spots().front;
    this.spot = name;
    this.pos = toV3([s.at[0], s.at[1], (s.z || 0) + EYE]);
    // drag mode starts looking at the DJ (or out at the crowd from the DJ's spot)
    const target = s.look === 'crowd' ? toV3([0, this.spots().middle.at[1], EYE]) : toV3([0, this.app.stage.djY, this.app.stage.riser.h + 1.4]);
    const d = target.sub(this.pos);
    this.look.yaw = 0;
    this.look.pitch = 0;
    this.baseYaw = Math.atan2(-d.x, -d.z);
    this.basePitch = Math.atan2(d.y, Math.hypot(d.x, d.z));
    if (this.look.mode === 'motion' && this.look.q) this._faceStage();
  }

  pose(p) {
    if (!p) return;
    if (p.aspect > 0.2 && p.aspect < 5) this.aspect = p.aspect;
    if (p.spot) this.goSpot(p.spot);
    if (!this.pos) this.goSpot('front');
    if (p.mode === 'motion' && p.alpha != null) {
      const q = new THREE.Quaternion().setFromEuler(new THREE.Euler(
        THREE.MathUtils.degToRad(p.beta), THREE.MathUtils.degToRad(p.alpha), -THREE.MathUtils.degToRad(p.gamma), 'YXZ'));
      q.multiply(Q1);
      q.multiply(new THREE.Quaternion().setFromAxisAngle(ZEE, -THREE.MathUtils.degToRad(p.orient || 0)));
      const first = this.look.mode !== 'motion' || !this.look.q;
      this.look.mode = 'motion';
      this.look.q = q;
      if (first || p.face) this._faceStage();
    } else if (p.mode === 'drag') {
      this.look.mode = 'drag';
      if (typeof p.yaw === 'number') this.look.yaw = p.yaw;
      if (typeof p.pitch === 'number') this.look.pitch = THREE.MathUtils.clamp(p.pitch, -1.45, 1.45);
    }
    if (p.move) {
      // a step along the ground, relative to where the view faces
      const yaw = this._yaw();
      const [fwd, right] = p.move;
      this.pos.x += -Math.sin(yaw) * fwd + Math.cos(yaw) * right;
      this.pos.z += -Math.cos(yaw) * fwd - Math.sin(yaw) * right;
      this.spot = 'walked';
    }
  }

  // the direction the view faces on the ground (radians, 0 = toward −z, the stage)
  _yaw() {
    if (this.look.mode === 'motion' && this.look.q) {
      const f = new THREE.Vector3(0, 0, -1).applyQuaternion(this._motionQuat());
      return Math.atan2(-f.x, -f.z);
    }
    return (this.baseYaw || 0) + this.look.yaw;
  }

  _motionQuat() {
    return new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 1, 0), this.offset).multiply(this.look.q);
  }

  // turn the phone's heading so it looks the way drag mode would at this spot (toward the DJ)
  _faceStage() {
    const f = new THREE.Vector3(0, 0, -1).applyQuaternion(this.look.q);
    this.offset = (this.baseYaw || 0) - Math.atan2(-f.x, -f.z);
  }

  // called by the app each frame, before its own render
  render() {
    if (!this.live || !this.pos || this.busy || !this.ph) return;
    const now = performance.now();
    if (now - this.lastShot < 1000 / this.fps - 2) return;
    this.lastShot = now;
    const app = this.app;
    const r = app.renderer;
    const cam = this.cam;
    cam.position.copy(this.pos);
    if (this.look.mode === 'motion' && this.look.q) cam.quaternion.copy(this._motionQuat());
    else cam.quaternion.setFromEuler(new THREE.Euler((this.basePitch || 0) + this.look.pitch, this._yaw(), 0, 'YXZ'));

    const size = r.getSize(new THREE.Vector2());
    let W, H;
    if (this.aspect < size.x / size.y) { H = size.y; W = Math.round(H * this.aspect); } else { W = size.x; H = Math.round(W / this.aspect); }
    cam.aspect = W / H;
    cam.fov = this.aspect < 1 ? 64 : 42;   // about what a phone's camera shows
    cam.updateProjectionMatrix();
    cam.updateMatrixWorld(true);
    r.setViewport(0, 0, W, H);
    r.setScissor(0, 0, W, H);
    r.setScissorTest(true);
    app.rig.updateHalos(app.view, cam);
    r.render(app.scene, cam);
    const pr = r.getPixelRatio();
    const long = 960;
    const ow = this.aspect < 1 ? Math.round(long * this.aspect) : long;
    const oh = this.aspect < 1 ? long : Math.round(long / this.aspect);
    if (this.out.width !== ow || this.out.height !== oh) { this.out.width = ow; this.out.height = oh; }
    const ch = app.canvas.height;
    this.ctx.drawImage(app.canvas, 0, ch - H * pr, W * pr, H * pr, 0, 0, ow, oh);
    r.setScissorTest(false);
    r.setViewport(0, 0, size.x, size.y);
    app.rig.updateHalos(app.view, app.cam.camera);
    this.busy = true;
    this.out.toBlob(async (blob) => {
      try { if (blob) this.ph.sendFrame(new Uint8Array(await blob.arrayBuffer())); this.frames++; } finally { this.busy = false; }
    }, 'image/jpeg', 0.72);
  }

  async _export(id, look = null) {
    this.exporting = true;
    this.app.emit('phone');
    try {
      const data = look ? await this.exportLook(look) : await this.exporter.exportUSDZ();
      this.ph.exportResult({ id, data, stats: this.exporter.lastStats });
    } catch (e) {
      console.error(e);
      this.ph.exportResult({ id, error: e.message || String(e) });
    } finally {
      this.exporting = false;
      this.app.emit('phone');
    }
  }

  // One of the built-in looks, frozen at its best moment (strobes held on), then the laptop goes
  // back to whatever it was showing.
  async exportLook(lookId) {
    const app = this.app;
    const was = { look: app.looks.look, time: app.looks.time };
    try {
      app.looks.freeze(lookId);
      for (let k = 0; k < 4; k++) app.rig.applyDmx(app.looks.update(0), app.time, 1);  // let colour wheels settle
      app.rig.update(app.view, app.shared, app.cam.camera);
      app.shadows.update(app.rig.lights || []);
      app.shadows.update(app.rig.lights || []);  // a second pass draws any tiles over the per-frame budget
      return await this.exporter.exportUSDZ();
    } finally {
      app.looks.look = was.look;
      app.looks.time = was.time;
      app.looks.still = false;
    }
  }

  // the same file, saved on this computer (to AirDrop, for instance)
  async saveFile(look = null) {
    const data = look ? await this.exportLook(look) : await this.exporter.exportUSDZ();
    return this.app.bridge.saveBinary('Save the AR file', `${this.app.stage.key}.usdz`, data);
  }
}
