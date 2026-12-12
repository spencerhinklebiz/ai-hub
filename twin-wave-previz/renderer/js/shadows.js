// Shadows from fixture light. Every spot-type fixture gets a 256 x 256 distance map in one shared
// 2048 x 2048 atlas (8 x 8 tiles, as many as the shader's lights): the distance from the lens to
// the nearest solid thing (sails, solid walls, scrim, booth, riser, stacks, the DJ and the crowd).
// A surface point farther from the lens than the map says is in shadow. Gauze doesn't cast shadows
// (light passes through it); LED tubes light all round and cast none.
//
// A tile is drawn again only when its fixture moves or turns, so a still rig costs nothing per
// frame and the moving heads cost one small render each. At most `budget` tiles are drawn per
// frame; the rest catch up over the next frames.

import * as THREE from 'three';
import { MAX_LIGHTS, ATLAS, ATLAS_N } from './surfaces.js';

const TILE = ATLAS / ATLAS_N;
const MAX_HALF = THREE.MathUtils.degToRad(75); // widest map (half angle); wider light falls outside unshadowed
const FAR = 120;

const distanceVertex = /* glsl */ `
  varying vec3 vW;
  void main() {
    vec4 p = vec4(position, 1.0);
    #ifdef USE_INSTANCING
      p = instanceMatrix * p;
    #endif
    vec4 w = modelMatrix * p;
    vW = w.xyz;
    gl_Position = projectionMatrix * viewMatrix * w;
  }
`;
const distanceFragment = /* glsl */ `
  uniform vec3 uFrom;
  varying vec3 vW;
  void main() { gl_FragColor = vec4(distance(vW, uFrom), 0.0, 0.0, 1.0); }
`;

export class Shadows {
  constructor(renderer, shared) {
    this.renderer = renderer;
    this.shared = shared;
    this.rt = new THREE.WebGLRenderTarget(ATLAS, ATLAS, {
      type: THREE.HalfFloatType, minFilter: THREE.NearestFilter, magFilter: THREE.NearestFilter, depthBuffer: true,
    });
    this.rt.scissorTest = true;
    this.scene = new THREE.Scene();
    this.cam = new THREE.PerspectiveCamera(90, 1, 0.05, FAR);
    this.mat = new THREE.ShaderMaterial({
      uniforms: { uFrom: { value: new THREE.Vector3() } },
      vertexShader: distanceVertex, fragmentShader: distanceFragment, side: THREE.DoubleSide,
    });
    this.tiles = new Map();          // fixture item -> { idx, pos, dir, tan, drawn }
    this.free = [];
    this.enabled = true;
    this.budget = 12;
    this.drawnLastFrame = 0;
    shared.uShadowAtlas.value = this.rt.texture;
  }

  // The solid things that cast shadows on this stage. Call after building the stage, and again
  // when the crowd is shown or hidden.
  setStage(built, { crowd = true } = {}) {
    this.built = built;
    this.scene.clear();
    const add = (m) => {
      if (!m || !m.isMesh) return;
      const mat = Array.isArray(m.material) ? m.material[0] : m.material;
      if (mat && mat.uniforms && mat.uniforms.uMode && mat.uniforms.uMode.value > 0.5) return; // gauze
      m.updateMatrixWorld(true);
      const c = m.isInstancedMesh
        ? new THREE.InstancedMesh(m.geometry, this.mat, m.count)
        : new THREE.Mesh(m.geometry, this.mat);
      if (m.isInstancedMesh) { c.instanceMatrix = m.instanceMatrix; c.count = m.count; }
      c.matrixAutoUpdate = false;
      c.matrix.copy(m.matrixWorld);
      c.frustumCulled = false;
      this.scene.add(c);
    };
    for (const m of built.occluders) add(m);
    built.dj.traverse(add);
    if (crowd && built.crowd) built.crowd.traverse(add);
    this.casters = this.scene.children.length;
    this.reset();
  }

  // Forget every tile (the casters changed).
  reset() {
    this.tiles.clear();
    this.free = Array.from({ length: ATLAS_N * ATLAS_N }, (_, i) => i);
  }

  // lights: the shader's lights in uniform order, each { key, pos, dir, cone, tube }.
  update(lights) {
    const S = this.shared.uLightShadow.value;
    this.shared.uShadowOn.value = this.enabled ? 1 : 0;
    for (let k = 0; k < MAX_LIGHTS; k++) S[k].set(-1, 1, 0);
    this.drawnLastFrame = 0;
    if (!this.enabled || !this.built) return;

    const seen = new Set();
    const toDraw = [];
    lights.forEach((L, k) => {
      if (L.tube || !L.key) return;
      seen.add(L.key);
      const half = Math.min(Math.acos(THREE.MathUtils.clamp(L.cone[0], -1, 1)) * 1.08, MAX_HALF);
      const tan = Math.tan(half);
      let t = this.tiles.get(L.key);
      if (!t) {
        if (!this.free.length) return;
        t = { idx: this.free.shift(), pos: new THREE.Vector3(), dir: new THREE.Vector3(), tan: 0, drawn: false };
        this.tiles.set(L.key, t);
      }
      const moved = !t.drawn || t.pos.distanceToSquared(L.pos) > 1e-6 || t.dir.dot(L.dir) < 0.99999 || Math.abs(t.tan - tan) > 1e-4;
      if (moved) toDraw.push({ t, L, tan, k });
      else S[k].set(t.idx, t.tan, 0);
    });
    // fixtures no longer lit give their tiles back
    for (const [key, t] of this.tiles) if (!seen.has(key)) { this.tiles.delete(key); this.free.push(t.idx); }

    // tiles never drawn first, then the ones that moved
    toDraw.sort((a, b) => (a.t.drawn ? 1 : 0) - (b.t.drawn ? 1 : 0));
    const r = this.renderer;
    const prev = { target: r.getRenderTarget(), tone: r.toneMapping, clear: r.getClearColor(new THREE.Color()), alpha: r.getClearAlpha() };
    let drawn = 0;
    for (const { t, L, tan, k } of toDraw) {
      if (drawn >= this.budget) {
        if (t.drawn) S[k].set(t.idx, t.tan, 0);   // an old map is closer than none
        continue;
      }
      if (drawn === 0) {
        r.toneMapping = THREE.NoToneMapping;
        r.setClearColor(new THREE.Color(1000, 0, 0), 1);
        r.setRenderTarget(this.rt);
      }
      this._drawTile(t.idx, L.pos, L.dir, tan);
      t.pos.copy(L.pos); t.dir.copy(L.dir); t.tan = tan; t.drawn = true;
      S[k].set(t.idx, tan, 0);
      drawn++;
    }
    if (drawn) {
      r.setRenderTarget(prev.target);
      r.toneMapping = prev.tone;
      r.setClearColor(prev.clear, prev.alpha);
    }
    this.drawnLastFrame = drawn;
  }

  // The same view the shader rebuilds from the light's position, direction and tan(half angle).
  _drawTile(idx, pos, dir, tan) {
    const cam = this.cam;
    cam.fov = THREE.MathUtils.radToDeg(2 * Math.atan(tan));
    cam.updateProjectionMatrix();
    cam.position.copy(pos);
    if (Math.abs(dir.y) > 0.99) cam.up.set(1, 0, 0); else cam.up.set(0, 1, 0);
    cam.lookAt(pos.x + dir.x, pos.y + dir.y, pos.z + dir.z);
    cam.updateMatrixWorld(true);
    this.mat.uniforms.uFrom.value.copy(pos);
    const x = (idx % ATLAS_N) * TILE, y = Math.floor(idx / ATLAS_N) * TILE;
    this.rt.viewport.set(x, y, TILE, TILE);
    this.rt.scissor.set(x, y, TILE, TILE);
    this.renderer.setRenderTarget(this.rt);
    this.renderer.clear();
    this.renderer.render(this.scene, cam);
  }

  dispose() {
    this.rt.dispose();
    this.mat.dispose();
  }
}
