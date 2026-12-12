// Projection: Resolume sends one canvas laid out like a video-wall controller (a grid of 1080p
// outputs); each projector takes one tile. Each projector's lens is fitted so its target surfaces
// fill its 16:9 frame, unless a real throw ratio is typed in. Surfaces are the only things that
// show the image, and anything between the lens and a surface blocks it.

import * as THREE from 'three';
import { toV3 } from './util.js';
import { distanceMaterial } from './surfaces.js';
import { defaultProjectorTargets } from './stageLoader.js';

export const DEFAULT_LAYOUT = {
  width: 3840, height: 2160, cols: 2, rows: 2,
  tiles: [{ col: 0, row: 0 }, { col: 1, row: 0 }, { col: 0, row: 1 }],
};

const ASPECT = 16 / 9;
const DIST_W = 1024, DIST_H = 576;

export const NO_STEER = { x: 0, y: 0, z: 0, pan: 0, tilt: 0, roll: 0 };
const WORLD_UP = new THREE.Vector3(0, 1, 0);

export class Projection {
  constructor(renderer, shared) {
    this.renderer = renderer;
    this.shared = shared;
    this.layout = structuredClone(DEFAULT_LAYOUT);
    this.projectors = [];   // { name, pos, cam, target, throwRatio, lumens, enabled, cone }
    this.occScene = new THREE.Scene();
    this.coneGroup = new THREE.Group();
    this.distTargets = [0, 1, 2].map(() => new THREE.WebGLRenderTarget(DIST_W, DIST_H, { type: THREE.HalfFloatType, depthBuffer: true }));
    this.source = new VideoSource();
    this.flipY = false;
    this.level = 1;
  }

  // overrides: per projector { target: {scrim, sails, span}, throwRatio, lumens, enabled, steer }
  // steer corrects the stage file: x right, y up, z upstage (metres, from the crowd's view);
  // pan right, tilt up, roll clockwise (degrees, added to the automatic aim).
  setStage(stage, built, overrides = []) {
    this.stage = stage;
    this.built = built;
    const defaults = defaultProjectorTargets(stage);
    this.projectors = stage.projectors.slice(0, 3).map((p, i) => {
      const o = overrides[i] || {};
      return {
        name: p.name,
        base: toV3(p.pos),
        pos: toV3(p.pos),
        steer: { ...NO_STEER, ...(o.steer || {}) },
        target: { ...defaults[i], ...(o.target || {}) },
        throwRatio: o.throwRatio || null,
        lumens: o.lumens || (i === 0 ? 7000 : 3500),
        enabled: o.enabled !== false,
        cam: new THREE.PerspectiveCamera(30, ASPECT, 0.2, 120),
        tan: new THREE.Vector2(1, 1),
      };
    });
    this._buildOccScene();
    this.refit();
  }

  overrides() {
    return this.projectors.map((p) => ({ target: p.target, throwRatio: p.throwRatio, lumens: p.lumens, enabled: p.enabled, steer: { ...p.steer } }));
  }

  _buildOccScene() {
    this.occScene.clear();
    for (const m of this.built.occluders) {
      m.updateMatrixWorld(true);
      const c = new THREE.Mesh(m.geometry, this._placeholder || (this._placeholder = new THREE.MeshBasicMaterial({ side: THREE.DoubleSide })));
      c.matrixAutoUpdate = false;
      c.matrix.copy(m.matrixWorld);
      c.userData.src = m;
      this.occScene.add(c);
    }
  }

  // Which surfaces each projector lights.
  receives(i, receiver) {
    const p = this.projectors[i];
    if (!p || !p.enabled) return false;
    if (receiver.kind === 'scrim') return !!p.target.scrim;
    if (receiver.kind === 'booth') return !!p.target.booth;
    if (receiver.booth && p.target.booth) return true;
    if (receiver.kind === 'sail') {
      if (p.target.sails === 'all') return true;
      if (p.target.sails === 'left') return receiver.centre.x < 0;
      if (p.target.sails === 'right') return receiver.centre.x >= 0;
      return false;
    }
    if (receiver.kind === 'fabric') return receiver.membrane ? sideOk(p.target.membranes, receiver.centre.x) : p.target.sails === 'all';
    return false;
  }

  _targetPoints(p) {
    const pts = [];
    const sc = this.built.scrim;
    if (p.target.scrim && sc) {
      const [u0, u1] = p.target.span || [0, 1];
      const U = sc.points.length - 1;
      for (let i = 0; i <= U; i++) {
        const u = i / U;
        if (u < u0 - 1e-6 || u > u1 + 1e-6) continue;
        for (const q of sc.points[i]) pts.push(toV3(q));
      }
    }
    if (p.target.booth && this.built.booth) {
      const b = new THREE.Box3().setFromObject(this.built.booth);
      for (const x of [b.min.x, b.max.x]) for (const y of [b.min.y, b.max.y]) for (const z of [b.min.z, b.max.z]) pts.push(new THREE.Vector3(x, y, z));
    }
    if (p.target.membranes) {
      for (const m of this.built.membranes || []) {
        const all = m.points.flat().map(toV3);
        const cx = all.reduce((s, v) => s + v.x, 0) / all.length;
        if (sideOk(p.target.membranes, cx)) pts.push(...all);
      }
    }
    if (!pts.length || (p.target.sails && p.target.sails !== 'none')) {
      for (const s of this.built.sails) {
        const r = { kind: 'sail', centre: s.centre };
        const i = this.projectors.indexOf(p);
        if (this.receives(i, r)) {
          const pos = s.mesh.geometry.getAttribute('position');
          for (let k = 0; k < pos.count; k += 7) pts.push(new THREE.Vector3().fromBufferAttribute(pos, k));
        }
      }
    }
    return pts;
  }

  refit() {
    for (const p of this.projectors) {
      const st = p.steer;
      p.pos.copy(p.base).add(new THREE.Vector3(st.x, st.y, -st.z));
      const pts = this._targetPoints(p);
      const cam = p.cam;
      cam.position.copy(p.pos);
      if (!pts.length) { cam.lookAt(p.pos.clone().add(new THREE.Vector3(0, 0, -1))); this._steerAim(p); cam.updateMatrixWorld(true); continue; }
      let tanH = 0.1, tanV = 0.1;
      const extent = () => {
        cam.updateMatrixWorld(true);
        const inv = cam.matrixWorldInverse;
        let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
        for (const q of pts) {
          const v = q.clone().applyMatrix4(inv);
          if (v.z > -0.05) continue;
          const x = v.x / -v.z, y = v.y / -v.z;
          minX = Math.min(minX, x); maxX = Math.max(maxX, x); minY = Math.min(minY, y); maxY = Math.max(maxY, y);
        }
        return isFinite(minX) ? { minX, maxX, minY, maxY } : null;
      };
      // aim along the average direction to the targets (stable even for a low lens looking steeply up)
      const mean = new THREE.Vector3();
      for (const q of pts) mean.add(q.clone().sub(p.pos).normalize());
      cam.lookAt(p.pos.clone().add(mean.normalize()));
      // then size the 16:9 frame round that aim so every target point is inside it
      const e = extent();
      if (e) {
        const halfX = Math.max(Math.abs(e.minX), Math.abs(e.maxX));
        const halfY = Math.max(Math.abs(e.minY), Math.abs(e.maxY));
        tanH = Math.max(halfX, halfY * ASPECT) * 1.02;
        tanV = tanH / ASPECT;
      }
      if (p.throwRatio) { tanH = 0.5 / p.throwRatio; tanV = tanH / ASPECT; }
      // the steer's aim goes on after the fit, so it moves the picture instead of being fitted away
      this._steerAim(p);
      p.tan.set(tanH, tanV);
      cam.fov = THREE.MathUtils.radToDeg(2 * Math.atan(tanV));
      cam.aspect = ASPECT;
      cam.updateProjectionMatrix();
      cam.updateMatrixWorld(true);
    }
    this._applyReceive();
    this.renderDistanceMaps();
    this._buildCones();
  }

  _steerAim(p) {
    const { pan, tilt, roll } = p.steer;
    const d = THREE.MathUtils.degToRad;
    if (pan) p.cam.rotateOnWorldAxis(WORLD_UP, -d(pan));
    if (tilt) p.cam.rotateX(d(tilt));
    if (roll) p.cam.rotateZ(-d(roll));
  }

  steer(i, change) {
    const p = this.projectors[i];
    if (!p) return;
    Object.assign(p.steer, change);
    this.refit();
  }

  _applyReceive() {
    for (const r of this.built.receivers) {
      const v = [0, 1, 2].map((i) => (this.receives(i, r) ? 1 : 0));
      r.mesh.material.uniforms.uReceive.value.set(v[0], v[1], v[2]);
    }
  }

  renderDistanceMaps() {
    const r = this.renderer;
    const prevTarget = r.getRenderTarget();
    const prevClear = r.getClearColor(new THREE.Color());
    const prevAlpha = r.getClearAlpha();
    const prevTone = r.toneMapping;
    r.toneMapping = THREE.NoToneMapping;
    r.setClearColor(new THREE.Color(1000, 0, 0), 1);
    this.projectors.forEach((p, i) => {
      this.occScene.overrideMaterial = distanceMaterial(p.pos);
      r.setRenderTarget(this.distTargets[i]);
      r.clear();
      r.render(this.occScene, p.cam);
      this.occScene.overrideMaterial.dispose();
    });
    this.occScene.overrideMaterial = null;
    r.setRenderTarget(prevTarget);
    r.setClearColor(prevClear, prevAlpha);
    r.toneMapping = prevTone;
    this.shared.uProjDist0.value = this.distTargets[0].texture;
    this.shared.uProjDist1.value = this.distTargets[1].texture;
    this.shared.uProjDist2.value = this.distTargets[2].texture;
  }

  // Faint lens cones through the haze (projection is light too), tinted by each tile's average colour.
  _buildCones() {
    this.coneGroup.clear();
    for (const p of this.projectors) {
      const d = 14;
      const corners = [[-1, -1], [1, -1], [1, 1], [-1, 1]].map(([sx, sy]) =>
        new THREE.Vector3(sx * p.tan.x * d, sy * p.tan.y * d, -d).applyMatrix4(p.cam.matrixWorld));
      const pos = [];
      for (let k = 0; k < 4; k++) {
        const a = corners[k], b = corners[(k + 1) % 4];
        pos.push(p.pos.x, p.pos.y, p.pos.z, a.x, a.y, a.z, b.x, b.y, b.z);
      }
      const g = new THREE.BufferGeometry();
      g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
      const alpha = new Float32Array(12);
      for (let k = 0; k < 4; k++) alpha.set([1, 0, 0], k * 3);
      g.setAttribute('fade', new THREE.BufferAttribute(alpha, 1));
      const m = new THREE.ShaderMaterial({
        uniforms: { uColor: { value: new THREE.Color(0, 0, 0) } },
        vertexShader: 'attribute float fade; varying float vF; void main(){ vF = fade; gl_Position = projectionMatrix*modelViewMatrix*vec4(position,1.0); }',
        fragmentShader: 'uniform vec3 uColor; varying float vF; void main(){ gl_FragColor = vec4(uColor*(0.15+0.85*vF), 1.0); }',
        transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, side: THREE.DoubleSide,
      });
      const mesh = new THREE.Mesh(g, m);
      mesh.frustumCulled = false;
      p.cone = mesh;
      this.coneGroup.add(mesh);
    }
  }

  tileUV(i) {
    const t = this.layout.tiles[i] || { col: 0, row: 0 };
    const w = 1 / this.layout.cols, h = 1 / this.layout.rows;
    return new THREE.Vector4(t.col * w, 1 - (t.row + 1) * h, w, h);
  }

  update(view) {
    const s = this.shared;
    const tex = this.source.texture();
    s.uCanvas.value = tex;
    s.uHasCanvas.value = tex ? 1 : 0;
    s.uProjCount.value = this.projectors.length;
    const avg = this.source.tileAverages(this.layout, this.projectors.length);
    this.projectors.forEach((p, i) => {
      s.uProjVP.value[i].multiplyMatrices(p.cam.projectionMatrix, p.cam.matrixWorldInverse);
      s.uProjPos.value[i].copy(p.pos);
      const t = this.tileUV(i);
      if (this.flipY) { t.y = t.y + t.w; t.w = -t.w; }
      s.uProjTile.value[i].copy(t);
      s.uProjTan.value[i].copy(p.tan);
      s.uProjGain.value[i] = p.enabled ? (p.lumens / 7000) * view.projectorLevel : 0;
      if (p.cone) {
        const c = avg[i] || [0, 0, 0];
        const g = p.enabled && tex ? 0.05 * view.haze * (p.lumens / 7000) * view.projectorLevel : 0;
        p.cone.material.uniforms.uColor.value.setRGB(c[0] * g, c[1] * g, c[2] * g);
      }
    });
  }

  // Masks: each projector's 1080p view, its surfaces white, everything else black.
  // Also a canvas template with each mask in its tile, to drop into Resolume as a guide.
  exportMasks() {
    const r = this.renderer;
    const W = 1920, H = 1080;
    const rt = new THREE.WebGLRenderTarget(W, H);
    const white = new THREE.MeshBasicMaterial({ color: 0xffffff, side: THREE.DoubleSide });
    const black = new THREE.MeshBasicMaterial({ color: 0x000000, side: THREE.DoubleSide });
    const prevTarget = r.getRenderTarget();
    const prevTone = r.toneMapping;
    r.toneMapping = THREE.NoToneMapping;
    const masks = [];
    const tpl = document.createElement('canvas');
    tpl.width = this.layout.width; tpl.height = this.layout.height;
    const tg = tpl.getContext('2d');
    tg.fillStyle = '#000'; tg.fillRect(0, 0, tpl.width, tpl.height);
    this.projectors.forEach((p, i) => {
      for (const c of this.occScene.children) {
        const rec = this.built.receivers.find((x) => x.mesh === c.userData.src);
        c.material = rec && this.receives(i, rec) ? white : black;
      }
      r.setRenderTarget(rt);
      r.setClearColor(0x000000, 1);
      r.clear();
      r.render(this.occScene, p.cam);
      const px = new Uint8Array(W * H * 4);
      r.readRenderTargetPixels(rt, 0, 0, W, H, px);
      const cv = document.createElement('canvas');
      cv.width = W; cv.height = H;
      const g = cv.getContext('2d');
      const img = g.createImageData(W, H);
      for (let y = 0; y < H; y++) img.data.set(px.subarray((H - 1 - y) * W * 4, (H - y) * W * 4), y * W * 4);
      g.putImageData(img, 0, 0);
      masks.push({ name: `mask_P${i + 1}_${this.stage.key}.png`, canvas: cv });
      const t = this.layout.tiles[i] || { col: 0, row: 0 };
      const tw = this.layout.width / this.layout.cols, th = this.layout.height / this.layout.rows;
      tg.drawImage(cv, t.col * tw, t.row * th, tw, th);
      tg.strokeStyle = '#ff3fb4'; tg.lineWidth = 4;
      tg.strokeRect(t.col * tw + 2, t.row * th + 2, tw - 4, th - 4);
      tg.fillStyle = '#ff3fb4'; tg.font = `${Math.round(th / 18)}px sans-serif`;
      tg.fillText(p.name, t.col * tw + 24, t.row * th + th / 12);
    });
    for (const c of this.occScene.children) c.material = this._placeholder;
    r.setRenderTarget(prevTarget);
    r.toneMapping = prevTone;
    rt.dispose(); white.dispose(); black.dispose();
    masks.push({ name: `canvas_template_${this.stage.key}.png`, canvas: tpl });
    return masks;
  }
}

// Fabric pieces a projector covers: true or 'all', or only those left or right of centre.
function sideOk(t, x) {
  if (t === 'left') return x < 0;
  if (t === 'right') return x >= 0;
  return !!t;
}

// ---------- video sources ----------

export class VideoSource {
  constructor() {
    this.kind = 'grid';
    this.tex = null;
    this.video = null;
    this.stream = null;
    this.frameTex = null;
    this.lastFrame = null;
    this.gridCanvas = null;
    this.sample = document.createElement('canvas');
    this.sample.width = 32; this.sample.height = 18;
    this.sampleCtx = this.sample.getContext('2d', { willReadFrequently: true });
    this.avgCache = [];
    this.frameCount = 0;
    this.label = 'Test grid';
    this.size = null;
  }

  stop() {
    if (this.stream) this.stream.getTracks().forEach((t) => t.stop());
    if (this.video) { this.video.pause(); this.video.removeAttribute('src'); this.video.load(); }
    if (this.lastFrame) { try { this.lastFrame.close(); } catch {} }
    this.tex?.dispose?.();
    this.stream = this.video = this.lastFrame = this.tex = null;
  }

  useNone() { this.stop(); this.kind = 'none'; this.label = 'No video'; }

  useGrid(layout, names) {
    this.stop();
    this.kind = 'grid';
    this.label = 'Test grid';
    const c = document.createElement('canvas');
    const scale = Math.min(1, 1920 / layout.width);
    c.width = Math.round(layout.width * scale);
    c.height = Math.round(layout.height * scale);
    drawTestGrid(c, layout, names);
    this.gridCanvas = c;
    this.tex = new THREE.CanvasTexture(c);
    this.tex.colorSpace = THREE.SRGBColorSpace;
    this.size = [layout.width, layout.height];
  }

  // Round bloom (the "radial" look from the early renders): a glowing disc on each projector that
  // hits the scrim, breathing and throwing rings outward. Colours: the stage's own radial colours
  // when it has them, else deep amber at the core into magenta.
  useBloom(layout, projectors, cols) {
    this.stop();
    this.kind = 'bloom';
    this.label = 'Round bloom';
    const c = document.createElement('canvas');
    const scale = Math.min(1, 1280 / layout.width);
    c.width = Math.round(layout.width * scale);
    c.height = Math.round(layout.height * scale);
    this.gridCanvas = c;
    this.bloom = { layout, onScrim: projectors.map((p) => !!p.target?.scrim), cols: cols || ['#ff7a1a', '#ff3fb4'], last: -1 };
    this.tex = new THREE.CanvasTexture(c);
    this.tex.colorSpace = THREE.SRGBColorSpace;
    this.size = [layout.width, layout.height];
    this._drawBloom(0);
  }

  _drawBloom(t) {
    const c = this.gridCanvas, g = c.getContext('2d'), { layout, onScrim, cols } = this.bloom;
    g.fillStyle = '#000'; g.fillRect(0, 0, c.width, c.height);
    const tw = c.width / layout.cols, th = c.height / layout.rows;
    const rgb = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
    const [A, B] = cols.map(rgb);
    const mix = (k, a) => `rgba(${A.map((v, i) => Math.round(v + (B[i] - v) * k)).join(',')},${a})`;
    onScrim.forEach((on, i) => {
      if (!on) return;
      const tl = layout.tiles[i] || { col: 0, row: 0 };
      const cx = (tl.col + 0.5) * tw, cy = (tl.row + 0.5) * th, R = Math.min(tw, th) * 0.49;
      const breathe = 0.9 + 0.1 * Math.sin(t * 2 * Math.PI / 6);        // one slow breath every 6 s
      // the body: hot core, colour shifting outward, soft edge
      const body = g.createRadialGradient(cx, cy, 0, cx, cy, R * breathe);
      body.addColorStop(0, 'rgba(255,240,220,1)');
      body.addColorStop(0.18, mix(0, 1));
      body.addColorStop(0.5, mix(0.55, 1));
      body.addColorStop(0.8, mix(1, 0.95));
      body.addColorStop(0.93, mix(1, 0.5));
      body.addColorStop(1, mix(1, 0));
      g.fillStyle = body;
      g.beginPath(); g.arc(cx, cy, R * breathe, 0, Math.PI * 2); g.fill();
      // rings opening outward, like petals unfolding, fading as they grow
      g.globalCompositeOperation = 'lighter';
      for (let k = 0; k < 4; k++) {
        const f = ((t / 8 + k / 4) % 1);
        const r = R * (0.15 + 0.85 * f);
        g.strokeStyle = `rgba(255,235,215,${0.5 * (1 - f) * (1 - f)})`;
        g.lineWidth = R * (0.05 + 0.08 * f);
        g.beginPath(); g.arc(cx, cy, r, 0, Math.PI * 2); g.stroke();
      }
      g.globalCompositeOperation = 'source-over';
    });
    this.tex.needsUpdate = true;
  }

  async useCamera(deviceId, label) {
    this.stop();
    this.stream = await navigator.mediaDevices.getUserMedia({
      video: { deviceId: deviceId ? { exact: deviceId } : undefined, width: { ideal: 3840 }, height: { ideal: 2160 }, frameRate: { ideal: 60 } },
      audio: false,
    });
    this._videoElement(this.stream, null);
    this.kind = 'camera';
    this.label = label || 'Camera input';
  }

  useFile(file) {
    this.stop();
    this._videoElement(null, URL.createObjectURL(file));
    this.kind = 'file';
    this.label = file.name;
  }

  _videoElement(stream, url) {
    const v = document.createElement('video');
    v.muted = true; v.loop = true; v.playsInline = true; v.autoplay = true;
    if (stream) v.srcObject = stream; else v.src = url;
    v.play().catch(() => {});
    this.video = v;
    this.tex = new THREE.VideoTexture(v);
    this.tex.colorSpace = THREE.SRGBColorSpace;
    v.addEventListener('loadedmetadata', () => (this.size = [v.videoWidth, v.videoHeight]));
  }

  // Syphon frames arrive as VideoFrames from the main process.
  useSyphon(label) {
    this.stop();
    this.kind = 'syphon';
    this.label = label || 'Syphon';
    this.tex = new THREE.VideoFrameTexture();
    this.tex.colorSpace = THREE.SRGBColorSpace;
  }

  pushFrame(frame) {
    if (this.kind !== 'syphon' || !this.tex) { frame.close(); return; }
    this.tex.setFrame(frame);
    if (this.lastFrame && this.lastFrame !== frame) { try { this.lastFrame.close(); } catch {} }
    this.lastFrame = frame;
    this.size = [frame.displayWidth, frame.displayHeight];
    this.frameCount++;
  }

  texture() {
    if (this.kind === 'none') return null;
    if (this.kind === 'bloom') {
      const t = performance.now() / 1000;
      if (t - this.bloom.last > 1 / 30) { this.bloom.last = t; this._drawBloom(t); }
    }
    if (this.kind === 'syphon' && !this.lastFrame) return null;
    return this.tex;
  }

  // Average colour of each tile (for the haze cones), refreshed every few frames.
  tileAverages(layout, n) {
    if (++this._tick % 6 !== 1 && this.avgCache.length) return this.avgCache;
    this._tick = this._tick || 1;
    let src = null;
    if (this.kind === 'grid' || this.kind === 'bloom') src = this.gridCanvas;
    else if ((this.kind === 'camera' || this.kind === 'file') && this.video?.readyState >= 2) src = this.video;
    else if (this.kind === 'syphon' && this.lastFrame) src = this.lastFrame;
    if (!src) return (this.avgCache = []);
    try {
      this.sampleCtx.drawImage(src, 0, 0, 32, 18);
      const d = this.sampleCtx.getImageData(0, 0, 32, 18).data;
      const out = [];
      for (let i = 0; i < n; i++) {
        const t = layout.tiles[i] || { col: 0, row: 0 };
        const x0 = Math.floor((t.col / layout.cols) * 32), x1 = Math.floor(((t.col + 1) / layout.cols) * 32);
        const y0 = Math.floor((t.row / layout.rows) * 18), y1 = Math.floor(((t.row + 1) / layout.rows) * 18);
        let r = 0, g = 0, b = 0, c = 0;
        for (let y = y0; y < y1; y++) for (let x = x0; x < x1; x++) { const k = (y * 32 + x) * 4; r += d[k]; g += d[k + 1]; b += d[k + 2]; c++; }
        out.push(c ? [r / c / 255, g / c / 255, b / c / 255] : [0, 0, 0]);
      }
      this.avgCache = out;
    } catch { this.avgCache = []; }
    return this.avgCache;
  }
}

VideoSource.prototype._tick = 0;

// A test card per tile: border, grid, centre cross, projector name, so the mapping can be checked.
export function drawTestGrid(c, layout, names) {
  const g = c.getContext('2d');
  g.fillStyle = '#000';
  g.fillRect(0, 0, c.width, c.height);
  const tw = c.width / layout.cols, th = c.height / layout.rows;
  const colours = ['#ff3fb4', '#3ee8ff', '#ffc75a', '#3dff7a'];
  for (let row = 0; row < layout.rows; row++) for (let col = 0; col < layout.cols; col++) {
    const i = layout.tiles.findIndex((t) => t.col === col && t.row === row);
    const x = col * tw, y = row * th;
    if (i < 0) {
      g.fillStyle = '#222'; g.font = `${Math.round(th / 14)}px sans-serif`; g.textAlign = 'center';
      g.fillText('unused output', x + tw / 2, y + th / 2);
      continue;
    }
    const col_ = colours[i % colours.length];
    g.strokeStyle = col_; g.lineWidth = Math.max(2, tw / 240);
    for (let k = 1; k < 16; k++) { g.globalAlpha = k % 4 ? 0.35 : 0.8; g.beginPath(); g.moveTo(x + (k * tw) / 16, y); g.lineTo(x + (k * tw) / 16, y + th); g.stroke(); }
    for (let k = 1; k < 9; k++) { g.globalAlpha = k % 3 ? 0.35 : 0.8; g.beginPath(); g.moveTo(x, y + (k * th) / 9); g.lineTo(x + tw, y + (k * th) / 9); g.stroke(); }
    g.globalAlpha = 1;
    g.lineWidth = Math.max(4, tw / 120);
    g.strokeRect(x + g.lineWidth / 2, y + g.lineWidth / 2, tw - g.lineWidth, th - g.lineWidth);
    g.beginPath(); g.arc(x + tw / 2, y + th / 2, th * 0.3, 0, Math.PI * 2); g.stroke();
    g.fillStyle = col_; g.font = `bold ${Math.round(th / 7)}px sans-serif`; g.textAlign = 'center'; g.textBaseline = 'middle';
    g.fillText(`P${i + 1}`, x + tw / 2, y + th / 2);
    g.font = `${Math.round(th / 22)}px sans-serif`;
    g.fillText(names?.[i] || '', x + tw / 2, y + th / 2 + th / 8);
    g.fillText('TOP', x + tw / 2, y + th / 14);
  }
}
