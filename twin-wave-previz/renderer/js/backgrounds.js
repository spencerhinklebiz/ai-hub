// Surroundings for the stage: forest, desert, warehouse, beach, or a 360° photo.
//
// The built-in ones are simple 3D scenery made with the same surface material as the
// stage, so your fixtures and projectors light the trees, dunes and walls. They are a
// night-time setting: "Background level" adds a little moonlight so they don't vanish.
// A 360° photo (equirectangular, 2:1) is a flat backdrop: fixtures don't light it.
//
// Everything is kept out of a clear area round the stage, the crowd and the camera
// presets (out to the 70 ft walk-up).

import * as THREE from 'three';
import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js';
import { surfaceMaterial, ensureEdge } from './surfaces.js';

export const BACKGROUNDS = [
  { id: 'none', label: 'None (black)' },
  { id: 'forest', label: 'Forest' },
  { id: 'desert', label: 'Desert' },
  { id: 'warehouse', label: 'Warehouse' },
  { id: 'beach', label: 'Beach' },
];

const GROUND_HALF = 120; // the stage's own ground is 240 m square

// moonlight: how much of each surface's own colour shows with no fixture on it
const MOON = 0.35; // fraction of the surface colour (linear) that shows by moonlight at level 1

export class Background {
  constructor(scene, shared) {
    this.scene = scene;
    this.shared = shared;
    this.root = null;
    this.mats = [];
    this.sky = null;
    this.id = 'none';
    this.photo = null; // THREE.Texture
  }

  // Rebuild for a stage (the clear area depends on its size).
  build(id, built, { low = false } = {}) {
    this.dispose();
    this.id = BACKGROUNDS.some((b) => b.id === id) ? id : 'none';
    this.built = built;
    const ground = built.root.getObjectByName('ground');
    if (ground) ground.visible = true;
    if (this.id === 'none') return;
    this.root = new THREE.Group();
    this.root.name = 'background';
    const clear = clearArea(built);
    const rng = mulberry32(11);
    const make = { forest, desert, warehouse, beach }[this.id];
    const out = make.call(this, clear, rng, low);
    if (out.hideGround && ground) ground.visible = false;
    if (out.groundColor && ground) ground.material.uniforms.uAlbedo.value.set(out.groundColor);
    this.groundColor = out.groundColor || null;
    if (out.sky) { this.sky = skyDome(out.sky); this.root.add(this.sky); }
    // beams stop at the warehouse walls and roof (trees and dunes are too detailed to test
    // every frame, so beams still pass through those)
    built.bgBlockers.length = 0;
    if (out.blocksBeams) built.bgBlockers.push(...this.root.children.filter((o) => o.isMesh && o !== this.sky));
    this.scene.add(this.root);
  }

  // level: 0..2 (moonlight on the scenery and sky brightness); photoLevel: 0..1
  setLevels(level, photoLevel) {
    for (const { mat, color } of this.mats) mat.uniforms.uEmissive.value.copy(color).multiplyScalar(MOON * level);
    if (this.sky) this.sky.material.uniforms.uLevel.value = level;
    this.scene.backgroundIntensity = photoLevel;
    if (this.sky) this.sky.visible = !this.photo;
  }

  setPhoto(texture) {
    if (this.photo) this.photo.dispose();
    this.photo = texture;
    this.scene.background = texture || new THREE.Color(0x020203);
    if (this.sky) this.sky.visible = !texture;
  }

  mat(color, opts = {}) {
    const c = new THREE.Color(color);
    const m = surfaceMaterial(this.shared, { albedo: c, ...opts });
    this.mats.push({ mat: m, color: c });
    return m;
  }

  add(geoms, color, opts) {
    if (!geoms.length) return null;
    const g = ensureEdge(mergeGeometries(geoms.map((x) => (x.index ? x.toNonIndexed() : x))));
    g.computeBoundingSphere();
    const mesh = new THREE.Mesh(g, this.mat(color, opts));
    this.root.add(mesh);
    return mesh;
  }

  dispose() {
    if (this.root) {
      this.scene.remove(this.root);
      this.root.traverse((o) => { if (o.geometry) o.geometry.dispose(); if (o.material) o.material.dispose(); });
    }
    if (this.built) {
      const ground = this.built.root.getObjectByName('ground');
      if (ground) { ground.visible = true; ground.material.uniforms.uAlbedo.value.set(0x16161a); }
      if (this.built.bgBlockers) this.built.bgBlockers.length = 0;
    }
    this.root = null;
    this.sky = null;
    this.mats = [];
  }
}

// The area kept clear: the stage, the crowd and every camera preset, plus a margin.
export function clearArea(built) {
  const b = built.bounds;
  const djZ = built.dj ? built.dj.position.z : 0;
  const halfX = Math.max(24, Math.abs(b.min.x) + 8, Math.abs(b.max.x) + 8);
  return {
    x0: -halfX, x1: halfX,
    z0: Math.min(b.min.z, djZ - 4) - 8,  // behind the stage
    z1: djZ + 26,                         // past the 70 ft walk-up
    top: Math.max(10, b.max.y + 4),
    djZ,
  };
}

// distance (m) from a point to the clear rectangle, 0 inside
function outside(c, x, z) {
  const dx = Math.max(c.x0 - x, 0, x - c.x1);
  const dz = Math.max(c.z0 - z, 0, z - c.z1);
  return Math.hypot(dx, dz);
}

function scatter(c, rng, count, minOut, maxR = GROUND_HALF - 4) {
  const pts = [];
  let guard = 0;
  while (pts.length < count && guard++ < count * 40) {
    const x = (rng() * 2 - 1) * maxR, z = (rng() * 2 - 1) * maxR;
    if (outside(c, x, z) < minOut) continue;
    pts.push([x, z]);
  }
  return pts;
}

// ---------- forest: conifers all round, denser further out ----------
function forest(c, rng, low) {
  const trunks = [], crowns = [], crownsDark = [];
  for (const [x, z] of scatter(c, rng, low ? 160 : 320, 2)) {
    const h = 9 + rng() * 10, r = 1.6 + rng() * 1.6;
    trunks.push(new THREE.CylinderGeometry(0.18, 0.3, h * 0.35, 6).translate(x, h * 0.175, z));
    const into = rng() < 0.5 ? crowns : crownsDark;
    for (let k = 0; k < 3; k++) {
      const ch = h * (0.42 - k * 0.07), cy = h * (0.3 + k * 0.2);
      into.push(new THREE.ConeGeometry(r * (1 - k * 0.24), ch, 8).rotateY(rng() * 6).translate(x, cy + ch / 2, z));
    }
  }
  this.add(trunks, 0x3b2b1e);
  this.add(crowns, 0x29452c);
  this.add(crownsDark, 0x1e3524);
  // undergrowth in the near band
  const bush = scatter(c, rng, low ? 40 : 90, 1, 70).map(([x, z]) => new THREE.IcosahedronGeometry(0.8 + rng() * 0.9, 0).scale(1.3, 0.7, 1.3).translate(x, 0.4, z));
  this.add(bush, 0x2c3f26);
  return { groundColor: 0x1b2416, sky: { top: 0x03050c, horizon: 0x1a2a40, stars: 0.5, moon: [0.7, 0.5, -0.6] } };
}

// ---------- desert: dunes rising out of the flat, rocks and cacti ----------
function desert(c, rng, low) {
  const seg = low ? 90 : 140;
  const g = new THREE.PlaneGeometry(GROUND_HALF * 2, GROUND_HALF * 2, seg, seg).rotateX(-Math.PI / 2);
  const p = g.attributes.position;
  for (let i = 0; i < p.count; i++) {
    const x = p.getX(i), z = p.getZ(i);
    const k = THREE.MathUtils.smoothstep(outside(c, x, z), 2, 40);
    const dune = 3.2 * Math.sin(x * 0.045 + Math.sin(z * 0.03) * 2) * Math.sin(z * 0.06 + x * 0.01) + 2.2 * Math.sin(x * 0.11 + z * 0.07) + 3.5;
    p.setY(i, k * Math.max(0, dune) * 1.6);
  }
  g.computeVertexNormals();
  this.add([g], 0x6b5639);
  const rocks = scatter(c, rng, low ? 25 : 50, 3).map(([x, z]) => new THREE.DodecahedronGeometry(0.6 + rng() * 1.8, 0).scale(1.4, 0.7, 1).rotateY(rng() * 6).translate(x, 0.2, z));
  this.add(rocks, 0x4a3a2c);
  const cacti = [];
  for (const [x, z] of scatter(c, rng, low ? 14 : 30, 3, 60)) {
    const h = 3 + rng() * 3;
    cacti.push(new THREE.CapsuleGeometry(0.28, h, 3, 8).translate(x, h / 2, z));
    for (const side of [-1, 1]) {
      if (rng() < 0.35) continue;
      const ay = h * (0.35 + rng() * 0.3), ah = 1 + rng() * 1.2;
      cacti.push(new THREE.CapsuleGeometry(0.18, 0.7, 3, 6).rotateZ(Math.PI / 2).translate(x + side * 0.55, ay, z));
      cacti.push(new THREE.CapsuleGeometry(0.18, ah, 3, 6).translate(x + side * 0.9, ay + ah / 2, z));
    }
  }
  this.add(cacti, 0x2f4a2a);
  return { hideGround: true, sky: { top: 0x020514, horizon: 0x262338, stars: 1, moon: [0.6, 0.45, -0.7] } };
}

// ---------- warehouse: a big concrete room with steel columns and roof trusses ----------
function warehouse(c) {
  const x0 = c.x0 - 6, x1 = c.x1 + 6, z0 = c.z0 - 4, z1 = c.z1 + 10, H = Math.max(14, c.top + 3);
  const W = x1 - x0, D = z1 - z0, cx = (x0 + x1) / 2, cz = (z0 + z1) / 2;
  const walls = [
    new THREE.PlaneGeometry(W, H).translate(cx, H / 2, z0),                                  // back, faces +z
    new THREE.PlaneGeometry(W, H).rotateY(Math.PI).translate(cx, H / 2, z1),                 // front
    new THREE.PlaneGeometry(D, H).rotateY(Math.PI / 2).translate(x0, H / 2, cz),             // left
    new THREE.PlaneGeometry(D, H).rotateY(-Math.PI / 2).translate(x1, H / 2, cz),            // right
  ];
  this.add(walls, 0x4a4744);
  this.add([new THREE.PlaneGeometry(W, D).rotateX(Math.PI / 2).translate(cx, H, cz)], 0x1c1c1e); // roof, faces down
  // a darker band of wall at the bottom (block work)
  const dado = [
    new THREE.PlaneGeometry(W, 3).translate(cx, 1.5, z0 + 0.02),
    new THREE.PlaneGeometry(W, 3).rotateY(Math.PI).translate(cx, 1.5, z1 - 0.02),
    new THREE.PlaneGeometry(D, 3).rotateY(Math.PI / 2).translate(x0 + 0.02, 1.5, cz),
    new THREE.PlaneGeometry(D, 3).rotateY(-Math.PI / 2).translate(x1 - 0.02, 1.5, cz),
  ];
  this.add(dado, 0x2a2928);
  const steel = [];
  const bay = 8;
  for (let z = z0; z <= z1 + 0.01; z += D / Math.round(D / bay)) {
    steel.push(new THREE.BoxGeometry(0.4, H, 0.4).translate(x0 + 0.25, H / 2, z), new THREE.BoxGeometry(0.4, H, 0.4).translate(x1 - 0.25, H / 2, z));
    steel.push(new THREE.BoxGeometry(W, 0.5, 0.25).translate(cx, H - 1.2, z));                     // truss bottom chord
    steel.push(new THREE.BoxGeometry(W, 0.25, 0.25).translate(cx, H - 0.2, z));                    // top chord
  }
  for (let x = x0; x <= x1 + 0.01; x += W / Math.round(W / bay)) {
    steel.push(new THREE.BoxGeometry(0.4, H, 0.4).translate(x, H / 2, z0 + 0.25), new THREE.BoxGeometry(0.4, H, 0.4).translate(x, H / 2, z1 - 0.25));
  }
  this.add(steel, 0x24272b);
  // roller doors on the side walls
  const doors = [-1, 1].map((s) => new THREE.PlaneGeometry(6, 5).rotateY(s < 0 ? Math.PI / 2 : -Math.PI / 2).translate(s < 0 ? x0 + 0.03 : x1 - 0.03, 2.5, cz));
  this.add(doors, 0x4a4d52);
  return { groundColor: 0x2b2b2d, blocksBeams: true };
}

// ---------- beach: sand sloping down to the sea behind the stage, palms ----------
function beach(c, rng, low) {
  const seg = low ? 90 : 130;
  const shore = c.z0 - 14; // the waterline, behind the stage
  const g = new THREE.PlaneGeometry(GROUND_HALF * 2, GROUND_HALF * 2, seg, seg).rotateX(-Math.PI / 2);
  const p = g.attributes.position;
  for (let i = 0; i < p.count; i++) {
    const x = p.getX(i), z = p.getZ(i);
    let y = 0;
    if (z < c.z0) y = -0.9 * THREE.MathUtils.smoothstep(c.z0 - z, 0, c.z0 - shore + 6); // slope to the sea
    const k = THREE.MathUtils.smoothstep(outside(c, x, z), 4, 40) * (z > c.z0 ? 1 : 0);
    y += k * (1.2 + 0.8 * Math.sin(x * 0.08) * Math.sin(z * 0.05));                     // low dunes inland
    p.setY(i, y);
  }
  g.computeVertexNormals();
  this.add([g], 0x6e6450);
  const sea = new THREE.PlaneGeometry(GROUND_HALF * 4, GROUND_HALF * 2).rotateX(-Math.PI / 2).translate(0, -0.35, shore - GROUND_HALF);
  this.add([sea], 0x0c1e2c);
  // surf line
  this.add([new THREE.PlaneGeometry(GROUND_HALF * 2, 1.2).rotateX(-Math.PI / 2).translate(0, -0.33, shore - 0.4)], 0x8fa3ad);
  // palms along the sides, leaning a little
  const trunks = [], fronds = [];
  const spots = scatter(c, rng, low ? 18 : 36, 2, 70).filter(([, z]) => z > shore + 4);
  for (const [x, z] of spots) {
    const h = 7 + rng() * 5, lean = (rng() - 0.5) * 0.5, dir = rng() * 6.28;
    const top = new THREE.Vector3(x + Math.cos(dir) * lean * h, h, z + Math.sin(dir) * lean * h);
    const curve = new THREE.QuadraticBezierCurve3(new THREE.Vector3(x, 0, z), new THREE.Vector3(x, h * 0.6, z), top);
    trunks.push(new THREE.TubeGeometry(curve, 8, 0.2, 6, false));
    for (let k = 0; k < 7; k++) {
      const a = (k / 7) * Math.PI * 2 + rng();
      const f = new THREE.ConeGeometry(0.5, 3.6, 4).scale(1, 1, 0.12).rotateZ(-Math.PI / 2).translate(1.8, 0, 0)
        .rotateZ(-0.35 - rng() * 0.3).rotateY(a).translate(top.x, top.y, top.z);
      fronds.push(f);
    }
  }
  this.add(trunks, 0x4a3b2a);
  this.add(fronds, 0x2a4a2a, { twoSided: true });
  return { hideGround: true, sky: { top: 0x020616, horizon: 0x1b2c46, stars: 0.8, moon: [-0.65, 0.4, -0.75] } };
}

// ---------- sky: gradient dome with stars and a moon (not lit by fixtures) ----------
function skyDome({ top, horizon, stars = 0, moon = null }) {
  const geo = new THREE.SphereGeometry(190, 48, 24);
  const mat = new THREE.ShaderMaterial({
    side: THREE.BackSide,
    depthWrite: false,
    uniforms: {
      uTop: { value: new THREE.Color(top) },
      uHorizon: { value: new THREE.Color(horizon) },
      uStars: { value: stars },
      uMoon: { value: moon ? new THREE.Vector3(...moon).normalize() : new THREE.Vector3(0, -1, 0) },
      uHasMoon: { value: moon ? 1 : 0 },
      uLevel: { value: 1 },
    },
    vertexShader: /* glsl */ `
      varying vec3 vDir;
      void main() { vDir = normalize(position); gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`,
    fragmentShader: /* glsl */ `
      uniform vec3 uTop, uHorizon, uMoon; uniform float uStars, uHasMoon, uLevel;
      varying vec3 vDir;
      float hash(vec3 p) { p = fract(p * 0.3183099 + 0.1); p *= 17.0; return fract(p.x * p.y * p.z * (p.x + p.y + p.z)); }
      void main() {
        vec3 d = normalize(vDir);
        float h = clamp(d.y, 0.0, 1.0);
        vec3 col = mix(uHorizon, uTop, pow(h, 0.45));
        if (uStars > 0.0 && d.y > 0.05) {
          vec3 cell = floor(d * 700.0);
          float s = hash(cell);
          col += vec3(step(0.9985, s) * (s - 0.9985) * 500.0 * uStars * smoothstep(0.05, 0.3, d.y));
        }
        if (uHasMoon > 0.5) {
          float m = dot(d, uMoon);
          col += vec3(0.9, 0.92, 1.0) * smoothstep(0.99955, 0.9997, m);      // disc
          col += vec3(0.05, 0.06, 0.09) * pow(max(m, 0.0), 40.0);            // glow
        }
        gl_FragColor = vec4(col * uLevel, 1.0);
        #include <tonemapping_fragment>
        #include <colorspace_fragment>
      }`,
  });
  const m = new THREE.Mesh(geo, mat);
  m.name = 'sky';
  m.renderOrder = -1;
  m.frustumCulled = false;
  return m;
}

function mulberry32(a) {
  return function () {
    a |= 0; a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
