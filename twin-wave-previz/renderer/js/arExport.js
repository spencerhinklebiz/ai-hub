// "Walk it in AR": the current stage, frozen as it looks right now, as a .usdz file for Apple's
// AR Quick Look (an iPhone opens it full size from a link, with real walking and tracking).
//
// The look is baked, not re-lit: every surface is drawn once with the previz's own surface shader
// into a texture (fixture light, projected video with its shadows, the house lights), tone-mapped
// like the screen, and stored as the surface's glow. Each triangle gets its own patch of texture,
// so any shape bakes, whatever its texture coordinates. Beams become soft glowing cones. Cables,
// guys and ropes become thin rods. The floor is a see-through layer that only shows the light
// pools, so the real ground shows everywhere else.
//
// Origin: the middle of the crowd area, on the floor. Units: metres (1:1).

import * as THREE from 'three';
import { USDZExporter } from 'three/addons/exporters/USDZExporter.js';
import { mergeGeometries, mergeVertices } from 'three/addons/utils/BufferGeometryUtils.js';
import { unzipSync, zipSync } from 'three/addons/libs/fflate.module.js';
import { toV3 } from './util.js';

const BAKE_VS = /* glsl */ `
  attribute float edge;
  attribute vec2 bakeUV;
  varying vec3 vWorld;
  varying vec3 vNormal;
  varying float vEdge;
  void main() {
    vec4 w = modelMatrix * vec4(position, 1.0);
    vWorld = w.xyz;
    vNormal = normalize(mat3(modelMatrix) * normal);
    vEdge = edge;
    gl_Position = vec4(bakeUV * 2.0 - 1.0, 0.0, 1.0);
  }
`;

// three.js's ACES filmic curve, so the bake matches the screen
function aces(r, g, b, exposure) {
  const k = exposure / 0.6;
  r *= k; g *= k; b *= k;
  const ir = 0.59719 * r + 0.35458 * g + 0.04823 * b;
  const ig = 0.07600 * r + 0.90834 * g + 0.01566 * b;
  const ib = 0.02840 * r + 0.13383 * g + 0.83777 * b;
  const fit = (v) => (v * (v + 0.0245786) - 0.000090537) / (v * (0.983729 * v + 0.4329510) + 0.238081);
  const fr = fit(ir), fg = fit(ig), fb = fit(ib);
  const cl = (v) => Math.min(1, Math.max(0, v));
  return [
    cl(1.60475 * fr - 0.53108 * fg - 0.07367 * fb),
    cl(-0.10208 * fr + 1.10813 * fg - 0.00605 * fb),
    cl(-0.00327 * fr - 0.07276 * fg + 1.07602 * fb),
  ];
}
const srgb = (c) => (c <= 0.0031308 ? 12.92 * c : 1.055 * Math.pow(c, 1 / 2.4) - 0.055);

// Give every triangle of a non-indexed geometry its own patch: triangles go in pairs into square
// cells, each one inset so neighbouring patches never bleed into each other.
function triangleAtlas(geom, maxSize = 1024) {
  const tris = geom.getAttribute('position').count / 3;
  const cells = Math.ceil(tris / 2);
  const n = Math.ceil(Math.sqrt(cells));
  const cell = Math.max(8, Math.min(48, Math.floor(maxSize / n)));
  const size = Math.min(maxSize, THREE.MathUtils.ceilPowerOfTwo(n * cell));
  const uv = new Float32Array(tris * 6);
  const pad = 1.5;
  for (let t = 0; t < tris; t++) {
    const c = t >> 1, upper = t & 1;
    const x0 = (c % n) * cell, y0 = Math.floor(c / n) * cell;
    const a = pad, b = cell - pad;
    // the lower-left and upper-right halves of the cell, with a gap along the diagonal
    const pts = upper
      ? [[b, a + 1.5], [b, b], [a + 1.5, b]]
      : [[a, a], [b - 1.5, a], [a, b - 1.5]];
    pts.forEach(([u, v], k) => { uv[t * 6 + k * 2] = (x0 + u) / size; uv[t * 6 + k * 2 + 1] = (y0 + v) / size; });
  }
  geom.setAttribute('bakeUV', new THREE.BufferAttribute(uv, 2));
  return size;
}

// the same triangles again, wound the other way with flipped normals, so the back can be seen
export function withBackFaces(geom) {
  if (geom.index) {
    // indexed: the vertices again with flipped normals, and every triangle wound the other way
    const n = geom.getAttribute('position').count;
    const merged = new THREE.BufferGeometry();
    for (const [k, attr] of Object.entries(geom.attributes)) {
      const arr = new attr.array.constructor(attr.array.length * 2);
      arr.set(attr.array);
      arr.set(attr.array, attr.array.length);
      if (k === 'normal') for (let i = attr.array.length; i < arr.length; i++) arr[i] = -arr[i];
      merged.setAttribute(k, new THREE.BufferAttribute(arr, attr.itemSize, attr.normalized));
    }
    const src = geom.index.array;
    const idx = new Uint32Array(src.length * 2);
    idx.set(src);
    for (let t = 0; t < src.length; t += 3) {
      idx[src.length + t] = src[t] + n;
      idx[src.length + t + 1] = src[t + 2] + n;
      idx[src.length + t + 2] = src[t + 1] + n;
    }
    merged.setIndex(new THREE.BufferAttribute(idx, 1));
    geom.dispose();
    return merged;
  }
  const g = geom;
  const n = g.getAttribute('position').count;
  const merged = new THREE.BufferGeometry();
  for (const [k, attr] of Object.entries(g.attributes)) {
    const size = attr.itemSize, src = attr.array;
    const arr = new src.constructor(src.length * 2);
    arr.set(src);
    for (let t = 0; t < n; t += 3) {
      for (const [from, to] of [[0, 0], [2, 1], [1, 2]]) {
        for (let c = 0; c < size; c++) {
          let v = src[(t + from) * size + c];
          if (k === 'normal') v = -v;
          arr[(n + t + to) * size + c] = v;
        }
      }
    }
    merged.setAttribute(k, new THREE.BufferAttribute(arr, size, attr.normalized));
  }
  geom.dispose();
  return merged;
}

// Share vertices that sit at the same place with the same normal and texture coordinate: the file
// stores each vertex once instead of once per triangle (most of an AR file is geometry text).
function shareVertices(geom) {
  if (geom.index) return geom;
  const g = mergeVertices(geom, 1e-4);
  if (g !== geom) geom.dispose();
  return g;
}

// Rewrite the exporter's geometry text more tightly: positions to 0.1 mm, normals to 0.001,
// texture coordinates to 0.00001 (a twentieth of a texel at 2048), no trailing zeros, no spaces in
// lists. Nothing visible changes; the file gets much smaller. Then zip it again with every file's
// data starting on a 64-byte boundary, as USDZ requires.
const NUM = /-?\d+\.\d+(?:e-?\d+)?/g;
function trimNumber(t, places) {
  let v = Number(t).toFixed(places);
  if (v.includes('.')) v = v.replace(/0+$/, '').replace(/\.$/, '');
  return v === '-0' ? '0' : v;
}
function compactLayer(text) {
  return text.split('\n').map((line) => {
    const m = line.match(/^\s*(point3f\[\] points|normal3f\[\] normals|texCoord2f\[\] primvars:st|int\[\] faceVertex\w+)\s*=/);
    if (!m) return line;
    const places = m[1].startsWith('point') ? 4 : m[1].startsWith('normal') ? 3 : 5;
    const head = line.slice(0, line.indexOf('=') + 1);
    let body = line.slice(head.length);
    if (!m[1].startsWith('int')) body = body.replace(NUM, (t) => trimNumber(t, places));
    return head + body.replace(/, /g, ',');
  }).join('\n');
}
export function compactUSDZ(data) {
  const files = unzipSync(data);
  const enc = new TextEncoder(), dec = new TextDecoder();
  const out = {};
  let offset = 0;
  for (const [name, bytes] of Object.entries(files)) {
    const file = name.endsWith('.usda') ? enc.encode(compactLayer(dec.decode(bytes))) : bytes;
    const nameLen = enc.encode(name).length;
    // local header (30 bytes) + name, then the extra field (4-byte header + padding) when needed
    let start = offset + 30 + nameLen;
    if (start % 64 === 0) {
      out[name] = file;
    } else {
      const pad = (64 - ((start + 4) % 64)) % 64;
      out[name] = [file, { extra: { 12345: new Uint8Array(pad) } }];
      start += 4 + pad;
    }
    offset = start + file.length;
  }
  return zipSync(out, { level: 0, mtime: new Date() });
}

export class ARExporter {
  constructor(app) {
    this.app = app;
    this.rt = null;
  }

  // the stage as it looks now, as a .usdz (Uint8Array)
  async exportUSDZ() {
    this.busy = true;
    try { return await this._exportUSDZ(); } finally { this.busy = false; }
  }

  async _exportUSDZ() {
    const app = this.app;
    const out = new THREE.Group();
    const stats = { baked: 0, flat: 0, beams: 0 };
    app.scene.updateMatrixWorld(true);
    const centre = this._crowdCentre();
    const exposure = app.renderer.toneMappingExposure;
    const dispose = [];

    const add = (geom, mat) => {
      geom.translate(-centre.x, 0, -centre.z);
      const m = new THREE.Mesh(geom, mat);
      out.add(m);
      return m;
    };

    // ---- surfaces: everything built with the surface shader
    const lines = [];
    app.built.root.traverse((o) => {
      if (!o.visible) return;
      let p = o.parent;
      while (p) { if (!p.visible) return; p = p.parent; }
      if (o.isLineSegments) { lines.push(o); return; }
      if (!o.isMesh || o.name === 'ground') return;
      if (o.isInstancedMesh) { this._instanced(o, add); stats.flat++; return; }
      const mat = o.material;
      if (mat?.uniforms?.uAlbedo && mat.fragmentShader) {
        const r = this._bake(o, exposure);
        if (r) {
          dispose.push(r.texture);
          const gauze = mat.uniforms.uMode.value > 0.5 || mat.uniforms.uOpacity.value < 0.999;
          const sm = new THREE.MeshStandardMaterial({
            color: 0x000000, emissive: 0xffffff, emissiveMap: r.texture,
            roughness: 1, metalness: 0, side: mat.side === THREE.DoubleSide || gauze ? THREE.DoubleSide : THREE.FrontSide,
          });
          if (gauze) { sm.map = r.texture; sm.transparent = true; }
          add(r.geometry, sm);
          stats.baked++;
          return;
        }
      }
      const g = o.geometry.clone().applyMatrix4(o.matrixWorld);
      add(g, new THREE.MeshStandardMaterial({ color: mat?.uniforms?.uAlbedo?.value || mat?.color || 0x333333, roughness: 0.9 }));
      stats.flat++;
    });

    // ---- the floor: only the light pools, see-through elsewhere
    const floor = this._bakeFloor(exposure, centre);
    if (floor) { dispose.push(floor.material.map); out.add(floor); }

    // ---- cables, guys and ropes: thin rods
    const rods = [];
    const up = new THREE.Vector3(0, 1, 0);
    for (const l of lines) {
      const p = l.geometry.getAttribute('position');
      const A = new THREE.Vector3(), B = new THREE.Vector3();
      for (let i = 0; i + 1 < p.count; i += 2) {
        A.fromBufferAttribute(p, i).applyMatrix4(l.matrixWorld);
        B.fromBufferAttribute(p, i + 1).applyMatrix4(l.matrixWorld);
        const len = A.distanceTo(B);
        if (len < 1e-3) continue;
        const c = new THREE.CylinderGeometry(0.009, 0.009, len, 4, 1, true);
        c.applyQuaternion(new THREE.Quaternion().setFromUnitVectors(up, B.clone().sub(A).normalize()));
        c.translate((A.x + B.x) / 2, (A.y + B.y) / 2, (A.z + B.z) / 2);
        rods.push(c);
      }
    }
    if (rods.length) add(mergeGeometries(rods), new THREE.MeshStandardMaterial({ color: 0x9a9aa6, emissive: 0x18181c, roughness: 0.6, metalness: 0.4 }));

    // ---- fixtures: dark bodies; when lit, a glowing lens, a soft beam fading from the source,
    // and LED tubes as glowing rods
    const bodies = [];
    // the see-through amount is in the texture itself, not in material.opacity, so every viewer agrees
    const fades = new Map();
    const glow = (col, peak) => {
      if (!fades.has(peak)) { const t = this._fadeTexture(peak); fades.set(peak, t); dispose.push(t); }
      const t = fades.get(peak);
      return new THREE.MeshStandardMaterial({ color: 0x000000, emissive: col, emissiveMap: t, map: t, transparent: true, side: THREE.DoubleSide });
    };
    for (const it of app.rig.items) {
      const lit = it.lit && it.litLevel > 0.02;
      const level = Math.min(1, it.litLevel || 0);
      const col = it.color.clone().multiplyScalar(level);
      if (it.tube) {
        const A = toV3(it.def.a), B = toV3(it.def.b);
        const rod = new THREE.CylinderGeometry(0.028, 0.028, A.distanceTo(B), 10, 1, false);
        rod.applyQuaternion(new THREE.Quaternion().setFromUnitVectors(up, B.clone().sub(A).normalize()));
        rod.translate((A.x + B.x) / 2, (A.y + B.y) / 2, (A.z + B.z) / 2);
        add(rod, lit
          ? new THREE.MeshStandardMaterial({ color: 0x000000, emissive: it.color.clone().lerp(new THREE.Color(1, 1, 1), 0.3).multiplyScalar(Math.max(0.35, level)) })
          : new THREE.MeshStandardMaterial({ color: 0x222228, roughness: 0.6 }));
        if (lit) stats.beams++;
        continue;
      }
      it.body?.group.updateMatrixWorld(true);
      const parts = [];
      it.body?.group.traverse((o) => { if (o.isMesh && o.visible && o !== it.body.lens) parts.push(o.geometry.clone().applyMatrix4(o.matrixWorld)); });
      // a fixture tilted on the floor would poke through it (and lift the whole stage in AR): sit it on the floor
      const low = Math.min(...parts.map((g) => { g.computeBoundingBox(); return g.boundingBox.min.y; }));
      const lift = low < 0 ? -low : 0;
      if (lift) parts.forEach((g) => g.translate(0, lift, 0));
      bodies.push(...parts);
      if (!lit || it.def.family === 'laser') continue;
      const dir = it.dir.clone().normalize();
      const aim = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 0, 1), dir);
      // the lens, glowing in the fixture's colour
      const lens = it.body.lens;
      const at = lens ? lens.getWorldPosition(new THREE.Vector3()) : it.head.clone();
      at.y += lift;
      const lr = lens ? (lens.geometry.parameters.radius || 0.08) : 0.08;
      const disc = new THREE.CircleGeometry(lr * 1.05, 20).applyQuaternion(aim).translate(at.x, at.y, at.z);
      add(disc, new THREE.MeshStandardMaterial({ color: 0x000000, emissive: it.color.clone().lerp(new THREE.Color(1, 1, 1), 0.35), side: THREE.DoubleSide }));
      // the beam: thin for beams and spots (as in the app), a soft wide cone for washes and uplights
      const cat = it.def.family === 'beam' ? 'beam' : 'wash';
      const angle = cat === 'beam' ? Math.min(it.beamAngle, 0.6) : Math.min(it.beamAngle, 40) * 0.9;
      const Lmax = cat === 'beam' ? 40 : 10;
      const r0 = cat === 'beam' ? 0.035 : lr;
      const cone = this._clippedCone(at, dir, r0, THREE.MathUtils.degToRad(angle / 2), Lmax, cat === 'beam' ? 8 : 28);
      add(cone, glow(col, cat === 'beam' ? 0.7 : 0.06));
      stats.beams++;
    }
    if (bodies.length) add(mergeGeometries(bodies.map((g) => (g.index ? g.toNonIndexed() : g)).map((g) => {
      for (const k of Object.keys(g.attributes)) if (!['position', 'normal', 'uv'].includes(k)) g.deleteAttribute(k);
      if (!g.getAttribute('uv')) g.setAttribute('uv', new THREE.BufferAttribute(new Float32Array(g.getAttribute('position').count * 2), 2));
      if (!g.getAttribute('normal')) g.computeVertexNormals();
      return g;
    })), new THREE.MeshStandardMaterial({ color: 0x1c1c20, roughness: 0.7 }));

    // AR Quick Look draws one side of each face only, and USDZ from three can't flag a material as
    // two-sided: give every two-sided surface (sails, scrims, gauze, beams) a back face of its own
    out.traverse((o) => {
      if (!o.isMesh) return;
      o.geometry = shareVertices(o.geometry);
      if (o.material.side !== THREE.DoubleSide) return;
      o.geometry = withBackFaces(o.geometry);
      o.material.side = THREE.FrontSide;
    });

    const exporter = new USDZExporter();
    const data = await exporter.parseAsync(out, {
      quickLookCompatible: true,
      ar: { anchoring: { type: 'plane' }, planeAnchoring: { alignment: 'horizontal' } },
    });
    out.traverse((o) => { o.geometry?.dispose(); o.material?.dispose?.(); });
    dispose.forEach((t) => t.dispose());
    const small = compactUSDZ(data);
    this.lastStats = { ...stats, bytes: small.byteLength, before: data.byteLength };
    return small;
  }

  // a beam cone whose every edge ray stops at the first thing it meets (fabric, the floor, the DJ,
  // the booth, stacks), so a wide flood never pokes through the scrim or a sail. v runs 0 at the
  // source to 1 at Lmax, so the fade is the same whether or not the beam is cut short.
  _clippedCone(at, dir, r0, half, Lmax, segs) {
    const u = new THREE.Vector3(1, 0, 0);
    if (Math.abs(dir.x) > 0.9) u.set(0, 1, 0);
    u.cross(dir).normalize();
    const w = new THREE.Vector3().crossVectors(dir, u).normalize();
    const t = Math.tan(half);
    const near = [], far = [], vs = [];
    // a thin beam is cut at one length (its centre line), or its edges would end at slightly
    // different places and the beam would look broken
    const thin = r0 < 0.05 && half < 0.01;
    const centre = thin ? this.app.rig._beamLength(at.clone().addScaledVector(dir, 0.05), dir, Lmax) + 0.05 : 0;
    for (let k = 0; k <= segs; k++) {
      const th = (k / segs) * Math.PI * 2;
      const off = u.clone().multiplyScalar(Math.cos(th)).addScaledVector(w, Math.sin(th));
      const n = at.clone().addScaledVector(off, r0);
      const d = dir.clone().addScaledVector(off, t).normalize();
      const start = n.clone().addScaledVector(d, 0.05);
      let L = thin ? centre : this.app.rig._beamLength(start, d, Lmax) + 0.05;
      if (d.y < -1e-3) L = Math.min(L, n.y / -d.y);            // the floor
      L = Math.max(0.15, Math.min(L, Lmax));
      near.push(n); far.push(n.clone().addScaledVector(d, L)); vs.push(L / Lmax);
    }
    const pos = [], uv = [];
    for (let k = 0; k < segs; k++) {
      const a = near[k], b = near[k + 1], c = far[k + 1], d = far[k];
      const ua = k / segs, ub = (k + 1) / segs;
      pos.push(...a.toArray(), ...b.toArray(), ...c.toArray(), ...a.toArray(), ...c.toArray(), ...d.toArray());
      uv.push(ua, 0, ub, 0, ub, vs[k + 1], ua, 0, ub, vs[k + 1], ua, vs[k]);
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
    g.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2));
    g.computeVertexNormals();
    return g;
  }

  // white, fading out along v (v = 0 at the source): makes beams soft at the far end
  _fadeTexture(peak) {
    const c = document.createElement('canvas');
    c.width = 4; c.height = 128;
    const g = c.getContext('2d');
    const grd = g.createLinearGradient(0, 128, 0, 0);       // canvas bottom = v 0 = the source
    grd.addColorStop(0, `rgba(255,255,255,${peak})`);
    grd.addColorStop(0.35, `rgba(255,255,255,${peak * 0.55})`);
    grd.addColorStop(1, 'rgba(255,255,255,0)');
    g.fillStyle = grd; g.fillRect(0, 0, 4, 128);
    const t = new THREE.CanvasTexture(c);
    t.colorSpace = THREE.SRGBColorSpace;
    return t;                                                // flipY stays true: an ordinary image
  }

  _crowdCentre() {
    const st = this.app.stage;
    if (st.crowd && st.crowd.round) return new THREE.Vector3(0, 0, -st.riser.cy); // in the round: the DJ is the middle
    const front = st.riser.cy - st.riser.d / 2 - 1.4;
    const depth = st.crowd ? st.crowd.d : 16;
    const cy = front - depth / 2;
    return new THREE.Vector3(0, 0, -cy); // stage y → three −z
  }

  _target(size) {
    if (!this.rt || this.rt.width !== size) {
      this.rt?.dispose();
      this.rt = new THREE.WebGLRenderTarget(size, size, { type: THREE.FloatType, depthBuffer: false, minFilter: THREE.NearestFilter, magFilter: THREE.NearestFilter });
    }
    return this.rt;
  }

  // draw a mesh into its own texture with its own surface shader; returns { geometry, texture }
  _bake(mesh, exposure) {
    if (mesh.geometry.userData.gridUV) return this._bakeGrid(mesh, exposure);
    let g = mesh.geometry.clone();
    if (!g.getAttribute('normal')) g.computeVertexNormals();
    if (g.index) g = g.toNonIndexed();
    if (!g.getAttribute('edge')) g.setAttribute('edge', new THREE.BufferAttribute(new Float32Array(g.getAttribute('position').count).fill(1), 1));
    const tris = g.getAttribute('position').count / 3;
    if (!tris) return null;
    const size = triangleAtlas(g, tris > 2000 ? 2048 : 1024);
    const src = mesh.material;
    const bakeMat = new THREE.ShaderMaterial({
      uniforms: src.uniforms, vertexShader: BAKE_VS, fragmentShader: src.fragmentShader,
      side: THREE.DoubleSide, depthTest: false, depthWrite: false, blending: THREE.NoBlending,
    });
    const pixels = this._render(g, mesh.matrixWorld, bakeMat, size);
    bakeMat.dispose();
    const tex = this._toTexture(pixels, size, exposure, false);
    // the exported geometry: in world space, using the atlas as its texture coordinates
    const eg = new THREE.BufferGeometry();
    eg.setAttribute('position', g.getAttribute('position').clone().applyMatrix4(mesh.matrixWorld));
    eg.setAttribute('normal', g.getAttribute('normal').clone().applyNormalMatrix(new THREE.Matrix3().getNormalMatrix(mesh.matrixWorld)));
    eg.setAttribute('uv', g.getAttribute('bakeUV'));
    g.dispose();
    return { geometry: eg, texture: tex };
  }

  // A grid surface (scrim, canopy, wall) has its own non-overlapping texture coordinates: bake into
  // those, so the geometry keeps its shared vertices and the texture has no seams. Texture size
  // follows the surface's size (about 3 cm a texel, between 256 and 2048).
  _bakeGrid(mesh, exposure) {
    const g = mesh.geometry.clone();
    if (!g.getAttribute('edge')) g.setAttribute('edge', new THREE.BufferAttribute(new Float32Array(g.getAttribute('position').count).fill(1), 1));
    g.setAttribute('bakeUV', g.getAttribute('uv').clone());
    g.computeBoundingBox();
    const span = g.boundingBox.getSize(new THREE.Vector3()).applyMatrix4(new THREE.Matrix4().extractRotation(mesh.matrixWorld)).length();
    const size = Math.min(2048, Math.max(256, THREE.MathUtils.ceilPowerOfTwo(Math.round(span / 0.03))));
    const src = mesh.material;
    const bakeMat = new THREE.ShaderMaterial({
      uniforms: src.uniforms, vertexShader: BAKE_VS, fragmentShader: src.fragmentShader,
      side: THREE.DoubleSide, depthTest: false, depthWrite: false, blending: THREE.NoBlending,
    });
    const pixels = this._render(g, mesh.matrixWorld, bakeMat, size);
    bakeMat.dispose();
    const tex = this._toTexture(pixels, size, exposure, false);
    const eg = new THREE.BufferGeometry();
    eg.setAttribute('position', g.getAttribute('position').clone().applyMatrix4(mesh.matrixWorld));
    eg.setAttribute('normal', g.getAttribute('normal').clone().applyNormalMatrix(new THREE.Matrix3().getNormalMatrix(mesh.matrixWorld)));
    eg.setAttribute('uv', g.getAttribute('uv').clone());
    eg.setIndex(g.index.clone());
    g.dispose();
    return { geometry: eg, texture: tex };
  }

  _render(geom, matrixWorld, material, size) {
    const r = this.app.renderer;
    const m = new THREE.Mesh(geom, material);
    m.matrixAutoUpdate = false;
    m.matrix.copy(matrixWorld);
    m.matrixWorld.copy(matrixWorld);
    m.frustumCulled = false;
    const scene = new THREE.Scene();
    scene.add(m);
    const cam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
    const rt = this._target(size);
    const prevTarget = r.getRenderTarget();
    const prevClear = r.getClearColor(new THREE.Color());
    const prevAlpha = r.getClearAlpha();
    r.setRenderTarget(rt);
    r.setClearColor(0x000000, 0);
    r.clear();
    r.render(scene, cam);
    const px = new Float32Array(size * size * 4);
    r.readRenderTargetPixels(rt, 0, 0, size, size, px);
    r.setRenderTarget(prevTarget);
    r.setClearColor(prevClear, prevAlpha);
    return px;
  }

  // tone-map, gamma-encode and fill the gaps around each patch so filtering never pulls in black
  _toTexture(px, size, exposure, floor) {
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = size;
    const ctx = canvas.getContext('2d');
    const img = ctx.createImageData(size, size);
    const d = img.data;
    const cover = new Uint8Array(size * size);
    for (let y = 0; y < size; y++) {
      for (let x = 0; x < size; x++) {
        const i = (y * size + x) * 4;
        const o = ((size - 1 - y) * size + x);   // GL rows run bottom-up
        const a = px[i + 3];
        if (a <= 0) continue;
        const [r, g, b] = aces(px[i], px[i + 1], px[i + 2], exposure);
        const R = srgb(r), G = srgb(g), B = srgb(b);
        d[o * 4] = R * 255; d[o * 4 + 1] = G * 255; d[o * 4 + 2] = B * 255;
        d[o * 4 + 3] = floor ? Math.min(255, (0.3 * R + 0.59 * G + 0.11 * B) * 255 * 2.2) : Math.min(255, a * 255);
        cover[o] = 1;
      }
    }
    if (!floor) {
      for (let pass = 0; pass < 3; pass++) {
        const next = cover.slice();
        for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) {
          const o = y * size + x;
          if (cover[o]) continue;
          for (const [dx, dy] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
            const X = x + dx, Y = y + dy;
            if (X < 0 || Y < 0 || X >= size || Y >= size) continue;
            const s = Y * size + X;
            if (!cover[s]) continue;
            d.set(d.subarray(s * 4, s * 4 + 4), o * 4);
            next[o] = 1;
            break;
          }
        }
        cover.set(next);
      }
    }
    ctx.putImageData(img, 0, 0);
    const tex = new THREE.CanvasTexture(canvas);
    tex.colorSpace = THREE.SRGBColorSpace;
    tex.flipY = true;  // canvas row 0 holds v = 1, like an ordinary image (the exporter flips it for USD)
    return tex;
  }

  _bakeFloor(exposure, centre) {
    const ground = this.app.built.root.getObjectByName('ground');
    if (!ground) return null;
    // the stage and crowd area with a margin, 1 texel ≈ 4 cm
    const box = new THREE.Box3();
    this.app.built.root.traverse((o) => { if (o.isMesh && o !== ground && !o.isInstancedMesh) box.expandByObject(o); });
    box.expandByScalar(3);
    const w = box.max.x - box.min.x, d = box.max.z - box.min.z;
    if (!(w > 0 && d > 0)) return null;
    const g = new THREE.PlaneGeometry(w, d, 1, 1).rotateX(-Math.PI / 2);
    g.translate((box.min.x + box.max.x) / 2, 0.01, (box.min.z + box.max.z) / 2);
    g.setAttribute('edge', new THREE.BufferAttribute(new Float32Array(4).fill(1), 1));
    g.setAttribute('bakeUV', g.getAttribute('uv').clone());
    const size = 2048;
    const bakeMat = new THREE.ShaderMaterial({
      uniforms: ground.material.uniforms, vertexShader: BAKE_VS, fragmentShader: ground.material.fragmentShader,
      side: THREE.DoubleSide, depthTest: false, depthWrite: false, blending: THREE.NoBlending,
    });
    // the ground is dark: bake what light lands on it as if it were white, then keep only the light
    const albedo = ground.material.uniforms.uAlbedo.value.clone();
    ground.material.uniforms.uAlbedo.value.setRGB(0.5, 0.5, 0.5);
    const ambient = this.app.shared.uAmbient.value.clone();
    this.app.shared.uAmbient.value.setScalar(0);
    const px = this._render(g, new THREE.Matrix4(), bakeMat, size);
    ground.material.uniforms.uAlbedo.value.copy(albedo);
    this.app.shared.uAmbient.value.copy(ambient);
    bakeMat.dispose();
    const tex = this._toTexture(px, size, exposure, true);
    tex.flipY = true;  // like the other bakes (checked from above: the tube pools sit under the tubes)
    g.deleteAttribute('bakeUV');
    g.deleteAttribute('edge');
    g.translate(-centre.x, 0, -centre.z);
    return new THREE.Mesh(g, new THREE.MeshStandardMaterial({ color: 0x000000, emissive: 0xffffff, emissiveMap: tex, map: tex, transparent: true }));
  }

  _instanced(o, add) {
    const parts = [];
    const m = new THREE.Matrix4();
    let base = o.geometry.clone();
    for (const k of Object.keys(base.attributes)) if (!['position', 'normal'].includes(k)) base.deleteAttribute(k);
    if (!base.getAttribute('normal')) base.computeVertexNormals();
    base = shareVertices(base);
    for (let i = 0; i < o.count; i++) {
      o.getMatrixAt(i, m);
      parts.push(base.clone().applyMatrix4(new THREE.Matrix4().multiplyMatrices(o.matrixWorld, m)));
    }
    base.dispose();
    if (!parts.length) return;
    const g = mergeGeometries(parts);
    parts.forEach((p) => p.dispose());
    g.setAttribute('uv', new THREE.BufferAttribute(new Float32Array(g.getAttribute('position').count * 2), 2));
    add(g, new THREE.MeshStandardMaterial({ color: 0x26262c, roughness: 0.9 }));
  }
}
