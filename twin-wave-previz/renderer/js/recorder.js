// Three-view recorder: renders three cameras every frame and writes three video files, each with
// the same audio from a Mac audio input (an audio interface, or a loopback such as BlackHole
// carrying what the DJ software plays). All three start on the same frame so they line up in an
// editor. Video streams to disk while recording, so a long set never has to fit in memory.

import * as THREE from 'three';
import { HFOV_DEG, vFovFromH } from './util.js';

export const VIEW_CHOICES = [
  { id: 'live', label: 'My view (follows me)' },
  { id: 'foh', label: 'Front of house, 24 ft' },
  { id: 'close', label: 'Close, 12 ft' },
  { id: 'far', label: 'Far, 60 ft' },
  { id: 'left', label: 'Left side' },
  { id: 'right', label: 'Right side' },
  { id: 'drift', label: 'Drift (slow side to side)' },
  { id: 'walkup', label: 'Walk-up (toward the stage and back)' },
  { id: 'walkupL', label: 'Walk-up from the left (30°, toward the stage and back)' },
  { id: 'walkupR', label: 'Walk-up from the right (30°, toward the stage and back)' },
  { id: 'arc', label: 'Arc (round the front)' },
  { id: 'top', label: 'Top' },
];

export const SIZES = { '1080': [1920, 1080], '720': [1280, 720] };

// Best first. H.264 + AAC in MP4 opens everywhere on a Mac (QuickTime, Final Cut, Premiere,
// Resolume). Which ones this build can encode depends on the platform, so the first supported
// one is used and the Record tab says which.
const VIDEO_TYPES = [
  { mime: 'video/mp4;codecs=avc1.64002A,mp4a.40.2', ext: 'mp4', label: 'MP4 (H.264 + AAC)', quicktime: true },
  { mime: 'video/mp4;codecs=avc1,mp4a.40.2', ext: 'mp4', label: 'MP4 (H.264 + AAC)', quicktime: true },
  { mime: 'video/mp4;codecs=avc1.64002A,opus', ext: 'mp4', label: 'MP4 (H.264 + Opus audio)', quicktime: false },
  { mime: 'video/mp4;codecs=avc1,opus', ext: 'mp4', label: 'MP4 (H.264 + Opus audio)', quicktime: false },
  { mime: 'video/webm;codecs=vp9,opus', ext: 'webm', label: 'WebM (VP9 + Opus)', quicktime: false },
];

export function pickVideoType() {
  if (!window.MediaRecorder) return null;
  return VIDEO_TYPES.find((t) => MediaRecorder.isTypeSupported(t.mime)) || null;
}

export function fileStamp(d = new Date()) {
  const p = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}_${p(d.getHours())}-${p(d.getMinutes())}-${p(d.getSeconds())}`;
}

export class MultiViewRecorder {
  constructor(app) {
    this.app = app;
    this.active = false;
    this.cams = [0, 1, 2].map(() => new THREE.PerspectiveCamera(40, 16 / 9, 0.05, 400));
    this.monitor = document.getElementById('recMonitor');
    this.audio = null; // { stream, ctx, analyser, deviceId }
  }

  // ---- audio input (also drives the level meter before and during recording)
  async listAudioInputs() {
    await this.app.bridge.askMicrophone?.();
    // device names only appear after one successful request for audio
    if (!this._askedOnce) {
      try { (await navigator.mediaDevices.getUserMedia({ audio: true })).getTracks().forEach((t) => t.stop()); } catch {}
      this._askedOnce = true;
    }
    const devs = await navigator.mediaDevices.enumerateDevices();
    return devs.filter((d) => d.kind === 'audioinput').map((d) => ({ id: d.deviceId, label: d.label || 'Audio input' }));
  }

  async openAudio(deviceId) {
    if (this.audio && this.audio.deviceId === deviceId) return this.audio;
    this.closeAudio();
    if (!deviceId) return null;
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        deviceId: { exact: deviceId },
        // music, not speech: no voice processing
        echoCancellation: false, noiseSuppression: false, autoGainControl: false,
        channelCount: { ideal: 2 }, sampleRate: { ideal: 48000 },
      },
    });
    const ctx = new AudioContext();
    const analyser = ctx.createAnalyser();
    analyser.fftSize = 1024;
    ctx.createMediaStreamSource(stream).connect(analyser);
    this.audio = { stream, ctx, analyser, deviceId, buf: new Float32Array(analyser.fftSize) };
    return this.audio;
  }

  closeAudio() {
    if (!this.audio || this.active) return;
    this.audio.stream.getTracks().forEach((t) => t.stop());
    this.audio.ctx.close().catch(() => {});
    this.audio = null;
  }

  // peak level 0..1 for the meter
  level() {
    const a = this.audio;
    if (!a) return 0;
    a.analyser.getFloatTimeDomainData(a.buf);
    let peak = 0;
    for (let i = 0; i < a.buf.length; i++) peak = Math.max(peak, Math.abs(a.buf[i]));
    return Math.min(1, peak);
  }

  // ---- recording
  async start({ views, audioDeviceId, size = '1080', fps = 30, folder }) {
    if (this.active) return;
    const type = pickVideoType();
    if (!type) throw new Error('Video recording is not available in this build.');
    if (!folder) throw new Error('Choose a folder for the recordings first.');
    const audio = audioDeviceId ? await this.openAudio(audioDeviceId) : null;
    const [w, h] = SIZES[size] || SIZES['1080'];
    const app = this.app;
    const stamp = fileStamp();
    const base = `${app.stage.key}_${stamp}`;

    // The 3D renderer draws at the recording size while recording; each view is copied out
    // to its own canvas, and the screen shows all three as a monitor.
    this.size = [w, h];
    this.prevPixelRatio = app.renderer.getPixelRatio();
    app.renderer.setPixelRatio(1);
    app.renderer.setSize(w, h, false);

    this.tracks = [];
    this.outputs = views.map((viewId, k) => {
      const canvas = document.createElement('canvas');
      canvas.width = w; canvas.height = h;
      const ctx = canvas.getContext('2d', { alpha: false });
      // frame rate 0: a frame is captured only when requestFrame() is called, once per render
      const vstream = canvas.captureStream(0);
      const vtrack = vstream.getVideoTracks()[0];
      const tracks = [vtrack];
      if (audio) tracks.push(audio.stream.getAudioTracks()[0].clone());
      const stream = new MediaStream(tracks);
      this.tracks.push(...tracks);
      const label = VIEW_CHOICES.find((v) => v.id === viewId)?.label || viewId;
      const name = `${base}_view${k + 1}-${viewId}.${type.ext}`;
      const rec = new MediaRecorder(stream, {
        mimeType: type.mime,
        videoBitsPerSecond: h >= 1080 ? 16e6 : 8e6,
        audioBitsPerSecond: 320000,
      });
      return { viewId, label, name, canvas, ctx, vtrack, rec, fileId: null, writes: Promise.resolve(), bytes: 0, error: null };
    });

    for (const o of this.outputs) {
      o.fileId = await app.bridge.recOpen(folder, o.name);
      o.rec.ondataavailable = (e) => {
        if (!e.data.size) return;
        // keep chunks in order: each write waits for the one before it
        o.writes = o.writes.then(async () => {
          const buf = new Uint8Array(await e.data.arrayBuffer());
          o.bytes += buf.length;
          await app.bridge.recWrite(o.fileId, buf);
        }).catch((err) => { o.error = err; });
      };
    }

    this.folder = folder;
    this.type = type;
    this.fps = fps;
    this.lastShot = -Infinity;
    this.frames = 0;
    this.startedAt = performance.now();
    this.t0 = app.time;
    this.active = true;
    for (const o of this.outputs) o.rec.start(1000); // same moment for all three
    this.renderViews(true); // first frame straight away
    document.body.classList.add('recording');
    app.emit('record');
  }

  async stop() {
    if (!this.active) return null;
    const app = this.app;
    this.active = false;
    const stopped = this.outputs.map((o) => new Promise((res) => { o.rec.onstop = res; }));
    this.outputs.forEach((o) => o.rec.state !== 'inactive' && o.rec.stop());
    await Promise.all(stopped);
    const saved = [];
    for (const o of this.outputs) {
      await o.writes;
      await app.bridge.recClose(o.fileId);
      saved.push({ name: o.name, bytes: o.bytes, error: o.error?.message || null });
    }
    this.tracks.forEach((t) => t.stop());
    this.tracks = [];
    document.body.classList.remove('recording');
    app.renderer.setPixelRatio(this.prevPixelRatio || 1);
    app.applyView();
    const seconds = (performance.now() - this.startedAt) / 1000;
    this.outputs = [];
    app.emit('record');
    return { folder: this.folder, files: saved, seconds, fps: this.frames / Math.max(seconds, 1e-3), format: this.type.label };
  }

  elapsed() { return this.active ? (performance.now() - this.startedAt) / 1000 : 0; }

  // frames actually recorded per second so far (what the files will play at)
  recordedFps() { const e = this.elapsed(); return e > 1 ? this.frames / e : 0; }

  _poseCamera(cam, viewId, t) {
    const live = this.app.cam.camera;
    if (viewId === 'live') {
      cam.position.copy(live.position);
      cam.quaternion.copy(live.quaternion);
    } else {
      const pose = this.app.cam.shotPose(viewId, t);
      cam.position.copy(pose.pos);
      cam.up.set(0, 1, 0);
      cam.lookAt(pose.look);
    }
    cam.aspect = 16 / 9;
    cam.fov = vFovFromH(HFOV_DEG, 16 / 9);
    cam.updateProjectionMatrix();
    cam.updateMatrixWorld(true);
  }

  // Called once per frame by the app instead of its normal render. Renders the three views at
  // most `fps` times a second (a 60 Hz screen does not need 60 renders for a 30 fps file).
  renderViews(force = false) {
    const app = this.app;
    const now = performance.now();
    if (!force && now - this.lastShot < 1000 / this.fps - 2) return;
    this.lastShot = now;
    this.frames++;
    const t = app.time - this.t0;
    this.outputs.forEach((o, k) => {
      const cam = this.cams[k];
      this._poseCamera(cam, o.viewId, t);
      app.rig.updateHalos(app.view, cam);
      app.renderer.render(app.scene, cam);
      o.ctx.drawImage(app.canvas, 0, 0);
      o.vtrack.requestFrame?.();
    });
    this._drawMonitor();
  }

  // the screen while recording: view 1 large on the left, views 2 and 3 stacked on the right
  _drawMonitor() {
    const m = this.monitor;
    if (!m) return;
    const W = m.clientWidth, H = m.clientHeight;
    if (!W || !H) return;
    if (m.width !== W || m.height !== H) { m.width = W; m.height = H; }
    const c = m.getContext('2d');
    c.fillStyle = '#000';
    c.fillRect(0, 0, W, H);
    const gap = 6;
    const bigW = Math.min((W - gap) * 2 / 3, (H) * 16 / 9);
    const bigH = bigW * 9 / 16;
    const smallW = Math.min(W - bigW - gap, (H - gap) / 2 * 16 / 9);
    const smallH = smallW * 9 / 16;
    const x0 = (W - bigW - gap - smallW) / 2, y0 = (H - Math.max(bigH, smallH * 2 + gap)) / 2;
    const rects = [[x0, y0, bigW, bigH], [x0 + bigW + gap, y0, smallW, smallH], [x0 + bigW + gap, y0 + smallH + gap, smallW, smallH]];
    this.outputs.forEach((o, k) => {
      const [x, y, w, h] = rects[k];
      c.drawImage(o.canvas, x, y, w, h);
      c.fillStyle = 'rgba(0,0,0,0.55)';
      c.fillRect(x, y, Math.min(w, 260), 22);
      c.fillStyle = '#ff4d6d';
      c.font = '12px -apple-system, system-ui, sans-serif';
      c.fillText(`● ${k + 1}  ${o.label}`, x + 8, y + 15);
    });
  }
}
