// The fixtures of one stage in 3D: bodies, movers that pan/tilt, beams in haze, halos at the source,
// and the light they throw onto the sails, scrim and floor (written into the surface shader's uniforms).

import * as THREE from 'three';
import { toV3, beamStrength } from './util.js';
import { MAX_LIGHTS } from './surfaces.js';
import { readChannels, decode, shutterState, wheelTarget, powerEstimate } from './patch.js';

const UP = new THREE.Vector3(0, 1, 0);

// ---------- beam shader: a thin cone that only shows where it passes through haze ----------
const beamVertex = /* glsl */ `
  uniform float uLength;
  uniform float uR0;
  uniform float uTan;
  varying float vT;
  varying vec3 vWorld;
  varying vec3 vNormalW;
  void main() {
    float t = position.y + 0.5;
    float a = atan(position.z, position.x);
    float r = uR0 + t * uLength * uTan;
    vec3 p = vec3(cos(a) * r, t * uLength, sin(a) * r);
    vec4 w = modelMatrix * vec4(p, 1.0);
    vWorld = w.xyz;
    vNormalW = normalize(mat3(modelMatrix) * vec3(cos(a), 0.0, sin(a)));
    vT = t;
    gl_Position = projectionMatrix * viewMatrix * w;
  }
`;
const beamFragment = /* glsl */ `
  uniform vec3 uColor;
  uniform float uIntensity;
  uniform float uLength;
  uniform vec3 uDir;
  varying float vT;
  varying vec3 vWorld;
  varying vec3 vNormalW;
  void main() {
    vec3 V = normalize(cameraPosition - vWorld);
    float core = pow(abs(dot(vNormalW, V)), 2.5);                 // soft edges, bright middle
    float along = exp(-vT * uLength / 22.0) * smoothstep(0.0, 0.02, vT);
    float g = 0.6;                                                // forward scatter (Henyey-Greenstein)
    float c = dot(uDir, V);
    float hg = (1.0 - g * g) / pow(1.0 + g * g - 2.0 * g * c, 1.5);
    float phase = 0.22 + 0.78 * hg / 4.0;
    vec3 col = uColor * uIntensity * core * along * phase;
    gl_FragColor = vec4(col, 1.0);
    #include <tonemapping_fragment>
    #include <colorspace_fragment>
  }
`;

let haloTexture = null;
function getHaloTexture() {
  if (haloTexture) return haloTexture;
  const c = document.createElement('canvas');
  c.width = c.height = 128;
  const g = c.getContext('2d');
  const grd = g.createRadialGradient(64, 64, 0, 64, 64, 64);
  grd.addColorStop(0, 'rgba(255,255,255,1)');
  grd.addColorStop(0.12, 'rgba(255,255,255,0.55)');
  grd.addColorStop(0.4, 'rgba(255,255,255,0.12)');
  grd.addColorStop(1, 'rgba(255,255,255,0)');
  g.fillStyle = grd;
  g.fillRect(0, 0, 128, 128);
  haloTexture = new THREE.CanvasTexture(c);
  haloTexture.colorSpace = THREE.SRGBColorSpace;
  return haloTexture;
}

// ---------- fixture bodies ----------
function bodyMat(color = 0x18181d) {
  return new THREE.MeshBasicMaterial({ color });
}

function moverBody() {
  const g = new THREE.Group();
  const base = new THREE.Mesh(new THREE.BoxGeometry(0.34, 0.13, 0.28), bodyMat());
  base.position.y = 0.065;
  g.add(base);
  const pan = new THREE.Group();
  pan.position.y = 0.13;
  g.add(pan);
  const yokeL = new THREE.Mesh(new THREE.BoxGeometry(0.04, 0.3, 0.1), bodyMat(0x202027));
  const yokeR = yokeL.clone();
  yokeL.position.set(-0.15, 0.15, 0);
  yokeR.position.set(0.15, 0.15, 0);
  pan.add(yokeL, yokeR);
  const tilt = new THREE.Group();
  tilt.position.y = 0.26;
  pan.add(tilt);
  const head = new THREE.Mesh(new THREE.CylinderGeometry(0.1, 0.12, 0.3, 16), bodyMat(0x1c1c22));
  tilt.add(head);
  const lens = new THREE.Mesh(new THREE.CircleGeometry(0.085, 16), new THREE.MeshBasicMaterial({ color: 0x111111 }));
  lens.rotation.x = -Math.PI / 2;
  lens.position.y = 0.151;
  tilt.add(lens);
  return { group: g, pan, tilt, lens, headOffset: new THREE.Vector3(0, 0.39, 0) };
}

function boxBody(w, h, d) {
  const g = new THREE.Group();
  const aimNode = new THREE.Group();
  g.add(aimNode);
  const box = new THREE.Mesh(new THREE.BoxGeometry(w, d, h), bodyMat());
  aimNode.add(box);
  const lens = new THREE.Mesh(new THREE.CircleGeometry(Math.min(w, h) * 0.32, 20), new THREE.MeshBasicMaterial({ color: 0x111111 }));
  lens.rotation.x = -Math.PI / 2;
  lens.position.y = d / 2 + 0.002;
  aimNode.add(lens);
  return { group: g, aimNode, lens };
}

function tubeBody(a, b) {
  const len = a.distanceTo(b);
  const g = new THREE.Group();
  const core = new THREE.Mesh(new THREE.CylinderGeometry(0.022, 0.022, len, 10), new THREE.MeshBasicMaterial({ color: 0x222228 }));
  const glow = new THREE.Mesh(new THREE.CylinderGeometry(0.09, 0.09, len, 12, 1, true),
    new THREE.MeshBasicMaterial({ color: 0x000000, transparent: true, blending: THREE.AdditiveBlending, depthWrite: false, opacity: 0.35 }));
  g.add(core, glow);
  g.position.copy(a).add(b).multiplyScalar(0.5);
  g.quaternion.setFromUnitVectors(UP, b.clone().sub(a).normalize());
  return { group: g, core, glow };
}

// ---------- the rig ----------
export class FixtureRig {
  constructor(stage, built, library, patch) {
    this.stage = stage;
    this.built = built;
    this.library = library;
    this.patch = patch;
    this.root = new THREE.Group();
    this.root.name = 'fixtures';
    this.beamGroup = new THREE.Group();
    this.haloGroup = new THREE.Group();
    this.root.add(this.beamGroup, this.haloGroup);
    this.raycaster = new THREE.Raycaster();
    this.items = stage.fixtures.map((f) => this._make(f));
    this.selected = null;
    this.marker = new THREE.Mesh(new THREE.SphereGeometry(0.28, 16, 12), new THREE.MeshBasicMaterial({ color: 0x55ffcc, wireframe: true }));
    this.marker.visible = false;
    this.root.add(this.marker);
    this.totalWatts = 0;
  }

  dispose() {
    this.root.traverse((o) => { o.geometry?.dispose?.(); if (o.material && !o.material.map) o.material.dispose?.(); });
  }

  _make(f) {
    const pos = toV3(f.pos);
    const item = {
      def: f,
      pos,
      head: pos.clone(),
      restDir: this._restDir(f, pos),
      dir: new THREE.Vector3(0, 1, 0),
      color: new THREE.Color(0, 0, 0),
      intensity: 0,
      wheelPos: 0,
      beamAngle: 25,
      power: 0,
      body: null,
      beam: null,
      halo: null,
    };
    item.dir.copy(item.restDir);
    if (f.family === 'beam') {
      const b = moverBody();
      b.group.position.copy(pos);
      item.body = b;
      this.root.add(b.group);
    } else if (f.a && f.b) {
      const b = tubeBody(toV3(f.a), toV3(f.b));
      item.body = b;
      item.tube = true;
      this.root.add(b.group);
    } else {
      const size = { flood: [0.38, 0.28, 0.12], par: [0.2, 0.2, 0.18], uplight: [0.14, 0.14, 0.1], bigUplight: [0.2, 0.2, 0.14], laser: [0.25, 0.15, 0.3] }[f.family] || [0.2, 0.2, 0.15];
      const b = boxBody(...size);
      b.group.position.copy(pos);
      b.aimNode.quaternion.setFromUnitVectors(UP, item.restDir);
      item.body = b;
      this.root.add(b.group);
    }
    if (!item.tube) {
      const halo = new THREE.Sprite(new THREE.SpriteMaterial({ map: getHaloTexture(), color: 0x000000, blending: THREE.AdditiveBlending, depthWrite: false, transparent: true }));
      halo.visible = false;
      this.haloGroup.add(halo);
      item.halo = halo;
    }
    return item;
  }

  _restDir(f, pos) {
    if (f.aim) return toV3(f.aim).sub(pos).normalize();
    if (f.family === 'par' && /dj/.test(f.group)) {
      const djHead = toV3([0, this.stage.djY, (this.stage.riser.h || 0) + 1.5]);
      return djHead.sub(pos).normalize();
    }
    return new THREE.Vector3(0, 1, 0);
  }

  profileOf(item) {
    const e = this.patch.live(item.def.id);
    return { entry: e, profile: e ? this.library.get(e.profile) : this.library.get(this.library.defaultFor(item.def.kind)) };
  }

  // ---- live: read the patched channels from the latest DMX
  applyDmx(universes, time, dt) {
    for (const it of this.items) {
      const { entry, profile } = this.profileOf(it);
      if (!entry || !profile) { it.intensity = 0; continue; }
      const { vals } = readChannels(entry, profile, universes);
      const d = decode(profile, entry, vals);
      it.beamAngle = profile.beamAngle;
      if (d.zoom !== null && profile.zoomRange) it.beamAngle = profile.zoomRange[0] + (profile.zoomRange[1] - profile.zoomRange[0]) * d.zoom;
      // colour: RGB mix, or the wheel's current slot
      let rgb = [1, 1, 1];
      if (d.rgb) rgb = d.rgb;
      else if (profile.colorWheel && d.wheel !== null) rgb = this._wheelColour(it, profile, d.wheel, dt);
      const dimmer = d.dimmer === null ? (d.rgb ? 1 : 1) : d.dimmer;
      const shutter = shutterState(profile, d.shutter, time);
      const m = Math.max(rgb[0], rgb[1], rgb[2], 1e-6);
      const level = d.rgb ? Math.min(1, m) : 1;
      it.color.setRGB(rgb[0] / m, rgb[1] / m, rgb[2] / m);
      it.intensity = dimmer * level * shutter;
      it.power = powerEstimate(profile, { intensity: it.intensity, rgbRaw: d.rgb, whiteOn: profile.channels.some((c, i) => c.type === 'white' && vals[i] > 5), dimmerRaw: dimmer });
      if (d.pan !== null && d.tilt !== null) it.dir.copy(dirFromPanTilt(d.pan, d.tilt));
      it.dmx = { vals, decoded: d, entry, profile };
    }
  }

  _wheelColour(it, profile, value, dt) {
    const slots = profile.colorWheel;
    const tgt = wheelTarget(profile, value);
    const n = slots.length;
    if (tgt.spin) it.wheelPos = (it.wheelPos + tgt.spin * dt) % n;
    else {
      // the wheel turns at a finite speed, so it passes through the colours in between
      const diff = tgt.index - it.wheelPos;
      const step = 14 * dt;
      it.wheelPos = Math.abs(diff) <= step ? tgt.index : it.wheelPos + Math.sign(diff) * step;
    }
    const c = new THREE.Color(slots[Math.round(it.wheelPos) % n].color);
    return [c.r, c.g, c.b];
  }

  // Halos at the sources, brighter when a fixture points at the viewer (forward scatter).
  // Separate from update() so each recorded camera gets halos that face it.
  updateHalos(view, camera) {
    const tmp = new THREE.Vector3();
    for (const it of this.items) {
      if (!it.halo) continue;
      const I = it.litLevel || 0;
      if (it.lit && view.halos) {
        tmp.copy(camera.position).sub(it.head).normalize();
        const facing = Math.max(0, tmp.dot(it.dir));
        const fs = 0.25 + 1.6 * Math.pow(facing, 6);
        const base = { beam: 0.9, flood: 1.1, par: 0.55, uplight: 0.45, bigUplight: 0.6 }[it.def.family] || 0.5;
        const s = base * (0.6 + 0.6 * Math.min(1, I)) * (0.5 + 0.5 * view.haze + 0.4 * fs);
        it.halo.scale.set(s, s, s);
        it.halo.position.copy(it.head);
        it.halo.material.color.copy(it.color).multiplyScalar(Math.min(1.5, I * fs * (0.35 + 0.65 * view.haze)));
        it.halo.visible = true;
      } else it.halo.visible = false;
    }
  }

  // ---- after state is set: move heads, draw beams and halos, fill the light uniforms
  update(view, uniforms, camera) {
    const lights = [];
    let watts = 0;
    for (const it of this.items) {
      const f = it.def;
      const { profile } = this.profileOf(it);
      const cat = profile?.category || 'wash';
      const I = it.intensity * view.fixtureLevel;
      watts += it.power || 0;

      // body pose
      if (f.family === 'beam') {
        const b = it.body;
        const d = it.dir;
        b.pan.rotation.y = Math.atan2(d.x, d.z);
        b.tilt.rotation.x = Math.acos(THREE.MathUtils.clamp(d.y, -1, 1));
        it.head.copy(it.pos).add(it.body.headOffset);
      } else if (it.tube) {
        it.head.copy(it.pos);
      } else {
        it.body.aimNode.quaternion.setFromUnitVectors(UP, it.dir);
        it.head.copy(it.pos).addScaledVector(it.dir, 0.1);
      }
      it.body.group.visible = view.showBodies;

      const lit = I > 0.003;
      const lensCol = it.color.clone().multiplyScalar(lit ? Math.min(0.85, 0.3 + 0.6 * I) : 0);
      if (it.body.lens) it.body.lens.material.color.copy(lit ? lensCol : new THREE.Color(0x111111));
      if (it.tube) {
        it.body.core.material.color.copy(lit ? it.color.clone().lerp(new THREE.Color(1, 1, 1), 0.4).multiplyScalar(Math.min(1, 0.25 + I)) : new THREE.Color(0x222228));
        it.body.glow.material.color.copy(it.color).multiplyScalar(lit ? 0.6 * I : 0);
      }

      // light on the surfaces
      if (lit) {
        const half = THREE.MathUtils.degToRad(Math.max(it.beamAngle, 1) / 2);
        const conc = Math.min((60 / Math.max(it.beamAngle, 1)) ** 2, 40);
        const watt = profile?.watts || 50;
        if (it.tube) {
          lights.push({ key: it, tube: true, pos: it.pos, dir: UP, col: it.color, i: I * watt * 0.012, cone: [-1, -1] });
        } else {
          lights.push({ key: it, pos: it.head, dir: it.dir, col: it.color, i: I * watt * 0.022 * conc, cone: [Math.cos(half * 1.25), Math.cos(half * 0.55)] });
        }
      }

      // beam through haze (beam category only, plus washes when asked for)
      const wantsBeam = lit && view.haze > 0 && (cat === 'beam' || cat === 'spot' || (view.washBeams && (cat === 'wash' || cat === 'uplight')));
      if (wantsBeam) {
        if (!it.beam) it.beam = this._makeBeam();
        // thin beams (Spencer): drawn narrower than true size
        const visualAngle = cat === 'beam' || cat === 'spot' ? Math.min(it.beamAngle, 0.5) : Math.min(it.beamAngle, 40) * 0.9;
        const len = this._beamLength(it.head, it.dir, 40);
        const u = it.beam.material.uniforms;
        u.uLength.value = len;
        u.uTan.value = Math.tan(THREE.MathUtils.degToRad(visualAngle / 2));
        u.uR0.value = cat === 'beam' ? 0.022 : 0.08;
        u.uDir.value.copy(it.dir);
        u.uColor.value.copy(it.color);
        const gain = cat === 'beam' || cat === 'spot' ? 0.45 : 0.03;
        u.uIntensity.value = I * view.haze * gain * beamStrength(it.color) * view.beamLevel;
        it.beam.position.copy(it.head);
        it.beam.quaternion.setFromUnitVectors(UP, it.dir);
        it.beam.visible = true;
      } else if (it.beam) it.beam.visible = false;

      it.lit = lit;
      it.litLevel = I;
    }
    this.totalWatts = watts;
    this.updateHalos(view, camera);

    // strongest lights first if there are too many for the shader
    lights.sort((a, b) => b.i - a.i);
    const n = Math.min(lights.length, MAX_LIGHTS);
    this.lights = lights.slice(0, n);   // in uniform order (shadows.js)
    uniforms.uLightCount.value = n;
    for (let k = 0; k < n; k++) {
      const L = lights[k];
      uniforms.uLightPos.value[k].copy(L.pos);
      uniforms.uLightDir.value[k].copy(L.dir);
      uniforms.uLightCol.value[k].set(L.col.r * L.i, L.col.g * L.i, L.col.b * L.i);
      uniforms.uLightCone.value[k].set(L.cone[0], L.cone[1]);
    }

    if (this.selected) {
      const it = this.items.find((x) => x.def.id === this.selected);
      this.marker.visible = !!it;
      if (it) this.marker.position.copy(it.head);
    } else this.marker.visible = false;
  }

  _makeBeam() {
    const geom = new THREE.CylinderGeometry(1, 1, 1, 14, 1, true);
    const mat = new THREE.ShaderMaterial({
      uniforms: {
        uLength: { value: 30 }, uR0: { value: 0.05 }, uTan: { value: 0.02 },
        uColor: { value: new THREE.Color(1, 1, 1) }, uIntensity: { value: 1 }, uDir: { value: new THREE.Vector3(0, 1, 0) },
      },
      vertexShader: beamVertex,
      fragmentShader: beamFragment,
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
      side: THREE.DoubleSide,
    });
    const m = new THREE.Mesh(geom, mat);
    m.frustumCulled = false;
    this.beamGroup.add(m);
    return m;
  }

  // A beam stops where it hits fabric, the floor, or something solid (the DJ, booth,
  // riser, speaker stacks, and warehouse walls when that background is on).
  _beamLength(origin, dir, max) {
    this.raycaster.set(origin, dir);
    this.raycaster.far = max;
    const b = this.built;
    const hits = this.raycaster.intersectObjects([...b.fabricMeshes, ...(b.beamBlockers || []), ...(b.bgBlockers || [])], false);
    return hits.length ? Math.max(0.2, hits[0].distance) : max;
  }

  select(id) { this.selected = id; }
}

// Pan/tilt in degrees -> direction (three.js). Floor mount: tilt 0 = straight up, pan 0 = facing the crowd.
export function dirFromPanTilt(panDeg, tiltDeg) {
  const p = THREE.MathUtils.degToRad(panDeg), t = THREE.MathUtils.degToRad(tiltDeg);
  return new THREE.Vector3(Math.sin(t) * Math.sin(p), Math.cos(t), Math.sin(t) * Math.cos(p));
}
