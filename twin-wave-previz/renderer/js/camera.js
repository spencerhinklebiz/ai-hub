// Human-eye camera: 50° horizontal field of view, eyes at 5'-9". Walk (WASD/arrows, drag to look),
// fly (Q/E up and down), or orbit round the stage. Camera presets glide smoothly.

import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { EYE_HEIGHT, HFOV_DEG, FT, vFovFromH, feetInches, easeInOut, toV3 } from './util.js';

export class CameraRig {
  constructor(canvas) {
    this.canvas = canvas;
    this.camera = new THREE.PerspectiveCamera(40, 16 / 9, 0.05, 400);
    this.mode = 'walk';
    this.yaw = 0;
    this.pitch = 0;
    this.keys = new Set();
    this.anim = null;
    this.orbit = new OrbitControls(this.camera, canvas);
    this.orbit.enabled = false;
    this.orbit.enableDamping = true;
    this.hfov = HFOV_DEG;
    this._bind();
  }

  _bind() {
    const c = this.canvas;
    let drag = null;
    c.addEventListener('pointerdown', (e) => {
      if (this.mode === 'orbit') return;
      drag = { x: e.clientX, y: e.clientY };
      c.setPointerCapture(e.pointerId);
      this.anim = null;
    });
    c.addEventListener('pointermove', (e) => {
      if (!drag) return;
      const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
      drag = { x: e.clientX, y: e.clientY };
      const k = THREE.MathUtils.degToRad(this.hfov) / c.clientWidth;
      this.yaw -= dx * k;
      this.pitch = THREE.MathUtils.clamp(this.pitch - dy * k, -1.45, 1.45);
    });
    c.addEventListener('pointerup', () => (drag = null));
    window.addEventListener('keydown', (e) => {
      if (e.target.closest('input, select, textarea')) return;
      this.keys.add(e.code);
      if (['KeyW', 'KeyA', 'KeyS', 'KeyD', 'ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'KeyQ', 'KeyE'].includes(e.code)) this.anim = null;
    });
    window.addEventListener('keyup', (e) => this.keys.delete(e.code));
    window.addEventListener('blur', () => this.keys.clear());
  }

  // Switching stages keeps the same viewpoint: the camera stays at the same place relative
  // to the DJ, looking the same way, and a moving preset keeps moving. Returns false on
  // the first stage (nothing to keep).
  setStage(stage, built) {
    const oldDj = this.djHead ? this.djHead.clone() : null;
    const oldFocus = this.focus ? this.focus.clone() : null;
    this.stage = stage;
    this.built = built;
    this.djHead = toV3([0, stage.djY, (stage.riser.h || 0) + 1.6]);
    // look-at height: the middle of the rig, or the DJ if there is no rig
    // the offline stills look up about 4° (floor rigs) to 13° (on the 4′ riser) from the front of house
    this.focus = new THREE.Vector3(0, (stage.riser.h || 0) + 2.15, this.djHead.z);
    if (!oldDj) { this.orbit.target.copy(this.focus); return false; }
    const shift = new THREE.Vector3(this.djHead.x - oldDj.x, 0, this.djHead.z - oldDj.z);
    this.camera.position.add(shift);
    if (this.mode === 'orbit') {
      // keep the orbit centred where it was relative to the stage
      this.orbit.target.add(shift);
      if (oldFocus && this.orbit.target.distanceTo(oldFocus.clone().add(shift)) < 0.01) this.orbit.target.copy(this.focus);
      this.orbit.update();
    }
    return true;
  }

  resize(w, h) {
    this.camera.aspect = w / h;
    this.camera.fov = vFovFromH(this.hfov, w / h);
    this.camera.updateProjectionMatrix();
  }

  setMode(mode) {
    this.mode = mode;
    this.orbit.enabled = mode === 'orbit';
    if (mode === 'orbit') {
      this.orbit.target.copy(this.focus);
      this.orbit.update();
    } else {
      // keep the current view direction
      const d = new THREE.Vector3();
      this.camera.getWorldDirection(d);
      this.yaw = Math.atan2(-d.x, -d.z);
      this.pitch = Math.asin(THREE.MathUtils.clamp(d.y, -1, 1));
      if (mode === 'walk') this.camera.position.y = EYE_HEIGHT;
    }
  }

  // Front of house: 24' from the DJ, straight on, eye height (the offline stills' default view).
  preset(name) {
    const st = this.stage;
    const djZ = this.djHead.z;
    const at = (x, dist, h = EYE_HEIGHT) => new THREE.Vector3(x, h, djZ + this._reach(dist));
    const look = this.focus.clone();
    const here = this.camera.position.clone();
    switch (name) {
      case 'foh': this._jump(at(0, 24 * FT), look); break;
      case 'close': this._jump(at(0, 12 * FT), look); break;
      case 'far': this._jump(at(0, 60 * FT), look); break;
      case 'left': this._jump(at(-8, 18 * FT), look); break;
      case 'right': this._jump(at(8, 18 * FT), look); break;
      case 'drift': case 'walkup': case 'walkupL': case 'walkupR': case 'arc':
        // keeps going back and forth until you drag, walk or pick another view
        if (this.mode === 'orbit') this.setMode('walk');
        this.anim = { name, t: 0 };
        break;
      case 'top': this._jump(new THREE.Vector3(0, 18, djZ + 14), new THREE.Vector3(0, 0, djZ - 2)); break;
      default: break;
    }
    return here;
  }

  // A preset's camera position and aim at time t (seconds), without touching the live camera.
  // Moving presets go back and forth so they keep moving for the whole length of a song.
  shotPose(name, t = 0) {
    const djZ = this.djHead.z;
    const at = (x, dist, h = EYE_HEIGHT) => new THREE.Vector3(x, h, djZ + this._reach(dist));
    const look = this.focus.clone();
    const pingPong = (seconds) => {
      const k = (t / seconds) % 2;
      return easeInOut(k <= 1 ? k : 2 - k);
    };
    switch (name) {
      case 'foh': return { pos: at(0, 24 * FT), look };
      case 'close': return { pos: at(0, 12 * FT), look };
      case 'far': return { pos: at(0, 60 * FT), look };
      case 'left': return { pos: at(-8, 18 * FT), look };
      case 'right': return { pos: at(8, 18 * FT), look };
      case 'drift': return { pos: at(-4, 26 * FT).lerp(at(4, 26 * FT), pingPong(20)), look };
      case 'walkup': return { pos: at(0, 70 * FT).lerp(at(0, 14 * FT), pingPong(24)), look };
      // walk up from 30° off centre, straight toward the DJ
      case 'walkupL': case 'walkupR': {
        const a = THREE.MathUtils.degToRad(name === 'walkupL' ? -30 : 30);
        const d = this._reach((70 + (14 - 70) * pingPong(24)) * FT);
        return { pos: new THREE.Vector3(d * Math.sin(a), EYE_HEIGHT, djZ + d * Math.cos(a)), look };
      }
      case 'arc': {
        const r = this._reach(26 * FT), ang = -0.7 + 1.4 * pingPong(24);
        return { pos: new THREE.Vector3(r * Math.sin(ang), EYE_HEIGHT, djZ + r * Math.cos(ang)), look };
      }
      case 'top': return { pos: new THREE.Vector3(0, 18, djZ + 14), look: new THREE.Vector3(0, 0, djZ - 2) };
      default: return null;
    }
  }

  // In the round the crowd surrounds the DJ and walls close it in, so distances from the DJ stop
  // a metre inside the crowd's front edge instead of passing through the wall.
  _reach(dist) {
    const c = this.stage && this.stage.crowd;
    if (!c || !c.round) return dist;
    return Math.min(dist, c.d / 2 - 1);
  }

  _jump(pos, look) {
    if (this.mode === 'orbit') {
      this.camera.position.copy(pos);
      this.orbit.target.copy(look);
      this.orbit.update();
      return;
    }
    this.camera.position.copy(pos);
    const d = look.clone().sub(pos).normalize();
    this.yaw = Math.atan2(-d.x, -d.z);
    this.pitch = Math.asin(d.y);
    this.anim = null;
  }

  update(dt) {
    const cam = this.camera;
    if (this.anim) {
      const a = this.anim;
      a.t += dt;
      const pose = this.shotPose(a.name, a.t);
      if (pose) {
        cam.position.copy(pose.pos);
        const d = pose.look.clone().sub(cam.position).normalize();
        this.yaw = Math.atan2(-d.x, -d.z);
        this.pitch = Math.asin(d.y);
      } else this.anim = null;
    }
    if (this.mode === 'orbit') {
      this.orbit.update();
      return;
    }
    const speed = (this.keys.has('ShiftLeft') || this.keys.has('ShiftRight') ? 5 : 1.5) * dt;
    const fwd = new THREE.Vector3(-Math.sin(this.yaw), 0, -Math.cos(this.yaw));
    const right = new THREE.Vector3(-fwd.z, 0, fwd.x);
    const k = this.keys;
    if (k.has('KeyW') || k.has('ArrowUp')) cam.position.addScaledVector(fwd, speed);
    if (k.has('KeyS') || k.has('ArrowDown')) cam.position.addScaledVector(fwd, -speed);
    if (k.has('KeyA') || k.has('ArrowLeft')) cam.position.addScaledVector(right, -speed);
    if (k.has('KeyD') || k.has('ArrowRight')) cam.position.addScaledVector(right, speed);
    if (this.mode === 'fly') {
      if (k.has('KeyE')) cam.position.y += speed;
      if (k.has('KeyQ')) cam.position.y = Math.max(0.3, cam.position.y - speed);
    } else if (!this.anim) cam.position.y = EYE_HEIGHT;
    cam.rotation.set(this.pitch, this.yaw, 0, 'YXZ');
  }

  // Corner label, as in the offline stills: distances to the rig front and the DJ, angle off centre, look-up angle.
  label() {
    const cam = this.camera;
    const p = cam.position;
    const toFront = Math.max(0, p.z - this.built.frontZ);
    const toDj = Math.hypot(p.x - this.djHead.x, p.z - this.djHead.z);
    const off = THREE.MathUtils.radToDeg(Math.atan2(p.x, p.z - this.djHead.z));
    const d = new THREE.Vector3();
    cam.getWorldDirection(d);
    const up = THREE.MathUtils.radToDeg(Math.asin(THREE.MathUtils.clamp(d.y, -1, 1)));
    const offTxt = Math.abs(off) < 2 ? 'straight on' : `${Math.abs(off).toFixed(0)}° ${off < 0 ? 'left' : 'right'} of centre`;
    const upTxt = Math.abs(up) < 1 ? 'looking level' : up > 0 ? `looking up ${up.toFixed(0)}°` : `looking down ${(-up).toFixed(0)}°`;
    const eye = Math.abs(p.y - EYE_HEIGHT) < 0.02 ? 'eye height 5′-9″' : `eye height ${feetInches(p.y)}`;
    return [
      `${feetInches(toFront)} to the front of the rig · ${feetInches(toDj)} to the DJ`,
      `${offTxt} · ${eye} · ${upTxt}`,
      `${this.hfov}° field of view`,
    ];
  }

  state() {
    return { mode: this.mode, pos: this.camera.position.toArray(), yaw: this.yaw, pitch: this.pitch };
  }
}
