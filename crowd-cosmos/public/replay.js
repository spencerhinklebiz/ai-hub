/* global CC, CCSky, Astro, Noise */
// #12 Ghost crowd replay: a recorded night becomes a poster ("the shape of the night")
// and a time-lapse you can record as video for the venue and the DJ.
(function () {
  const q = new URLSearchParams(location.search);
  if (q.get('ui') === '0') document.body.classList.add('noui');
  const canvas = document.getElementById('c');
  const ctx = canvas.getContext('2d');
  const msg = (t) => { document.getElementById('msg').textContent = t; };
  let W, H;
  function resize() { const dpr = Math.min(2, devicePixelRatio || 1); W = canvas.width = innerWidth * dpr; H = canvas.height = innerHeight * dpr; draw(); }
  addEventListener('resize', resize);

  const MODE_COL = { crowd: '#8be9ff', sky: '#b48cff', heart: '#ff5a7a', constellations: '#cfd8ff', moon: '#e8ecff', chant: '#7ff0d0', signs: '#ffb36b' };
  let night = null, view = q.get('view') || 'poster', lapse = { i: 0, speed: 120, parts: [], playing: false };

  // ---------- loading ----------
  if (!q.has('demo')) fetch('api/recordings').then((r) => r.json()).then((list) => {
    for (const f of list) document.getElementById('pick').add(new Option(f.name.replace('.jsonl', '').replace('T', ' '), f.name));
  }).catch(() => {});
  document.getElementById('pick').onchange = (e) => load(e.target.value);
  document.getElementById('file').onchange = async (e) => { const f = e.target.files[0]; if (f) setNight(parse(await f.text(), f.name)); };

  async function load(name) {
    if (!name) return;
    if (name === 'demo') return setNight(demoNight(+(q.get('seed') || 3)));
    msg('Loading…');
    const text = await (await fetch('recordings/' + encodeURIComponent(name))).text();
    setNight(parse(text, name));
  }
  function parse(text, name) {
    const lines = text.split('\n').filter(Boolean).map((l) => { try { return JSON.parse(l); } catch { return null; } }).filter(Boolean);
    const meta = lines.find((l) => l.kind === 'meta') || {};
    return { name, meta, frames: lines.filter((l) => l.t) };
  }
  function setNight(n) {
    night = n;
    if (!night.frames.length) { msg('That night has no crowd data in it.'); return; }
    summarise(night);
    msg(`${night.frames.length.toLocaleString()} moments · ${fmtDur(night.span)}`);
    lapse.i = 0; lapse.playing = view === 'lapse';
    draw();
  }

  function summarise(n) {
    const f = n.frames;
    n.t0 = f[0].t; n.t1 = f[f.length - 1].t; n.span = n.t1 - n.t0;
    n.peak = f.reduce((a, b) => (b.e * Math.sqrt(b.n) > a.e * Math.sqrt(a.n) ? b : a));
    n.maxN = Math.max(...f.map((x) => x.n));
    n.constellations = f.reduce((s, x, i) => s + (i && x.k > f[i - 1].k ? x.k - f[i - 1].k : 0), 0);
    const chords = {};
    f.forEach((x) => { if (x.chord) chords[x.chord] = (chords[x.chord] || 0) + 1; });
    n.topChord = Object.entries(chords).sort((a, b) => b[1] - a[1])[0];
    const bpms = f.filter((x) => x.bpm > 0).map((x) => x.bpm);
    n.peakBpm = bpms.length ? Math.max(...bpms) : 0;
    const signTotals = new Array(12).fill(0);
    f.forEach((x) => (x.s || []).forEach((c, i) => { signTotals[i] = Math.max(signTotals[i], c); }));
    n.topSign = signTotals.some((c) => c) ? signTotals.indexOf(Math.max(...signTotals)) : null;
  }

  // ---------- made-up night for the demo ----------
  function demoNight(seed) {
    let s = seed;
    const r = () => { s = (s * 16807) % 2147483647; return s / 2147483647; };
    const start = Date.parse('2026-12-12T03:00:00Z'); // 7pm Pacific
    const frames = [];
    const modes = ['crowd', 'sky', 'crowd', 'heart', 'constellations', 'crowd', 'chant', 'moon', 'crowd', 'signs', 'crowd'];
    let n = 5, k = 0;
    for (let i = 0; i < 5 * 3600; i += 5) {
      const h = i / 3600;
      const target = 20 + 220 * Math.min(1, h / 2.2) * (h > 4.2 ? Math.max(0.2, 1 - (h - 4.2) * 1.5) : 1);
      n += (target - n) * 0.01 + (r() - 0.5) * 2;
      const drop = Math.pow(Math.max(0, Math.sin(i / 300 * Math.PI)), 6);
      const e = Math.max(0, Math.min(1, 0.15 + 0.45 * Math.min(1, h / 3) + 0.4 * drop + (r() - 0.5) * 0.08));
      const mode = modes[Math.min(modes.length - 1, Math.floor(h / 5 * modes.length))];
      if (mode === 'constellations' && r() < 0.15) k++;
      frames.push({ t: start + i * 1000, mode, n: Math.round(n), e, tx: Math.sin(i / 700) * 0.6, ty: Math.cos(i / 900) * 0.4, bpm: mode === 'heart' ? 78 + e * 40 : 0, chord: mode === 'chant' ? (r() < 0.6 ? 'Dm' : 'F') : '', v: mode === 'chant' ? Math.round(n * 0.3) : 0, k: mode === 'constellations' ? k % 7 : 0, taps: Math.round(e * n * 0.2), s: Array.from({ length: 12 }, () => Math.round(n / 12 * (0.5 + r()))) });
    }
    return { name: 'demo', meta: { venue: { name: 'Demo venue', lat: 34.0522, lon: -118.2437 }, startedAt: start }, frames };
  }

  // ---------- poster ----------
  function drawPoster() {
    const n = night;
    ctx.fillStyle = '#030309'; ctx.fillRect(0, 0, W, H);
    const cx = W / 2, cy = H * 0.53, R = Math.min(W, H * 0.82) * 0.4;
    const ang = (t) => -Math.PI / 2 + ((t - n.t0) / n.span) * Math.PI * 2 * 0.94;
    // Hour ticks
    ctx.strokeStyle = 'rgba(255,255,255,0.12)'; ctx.lineWidth = 1;
    const firstHour = Math.ceil(n.t0 / 3600000) * 3600000;
    for (let t = firstHour; t <= n.t1; t += 3600000) {
      const a = ang(t);
      ctx.beginPath(); ctx.moveTo(cx + Math.cos(a) * R * 0.3, cy + Math.sin(a) * R * 0.3); ctx.lineTo(cx + Math.cos(a) * R * 1.05, cy + Math.sin(a) * R * 1.05); ctx.stroke();
      CC.text(ctx, new Date(t).toLocaleTimeString(undefined, { hour: 'numeric' }), cx + Math.cos(a) * R * 1.12, cy + Math.sin(a) * R * 1.12, R * 0.035, 'rgba(255,255,255,0.45)', 'center', 500);
    }
    // Energy x crowd size, as a glowing band coloured by mode.
    ctx.globalCompositeOperation = 'lighter';
    const step = Math.max(1, Math.floor(n.frames.length / 1800));
    for (let i = 0; i < n.frames.length; i += step) {
      const f = n.frames[i];
      const a = ang(f.t);
      const r0 = R * 0.34, r1 = r0 + R * 0.62 * f.e * (0.35 + 0.65 * f.n / n.maxN);
      ctx.strokeStyle = CC.withAlpha(MODE_COL[f.mode] || '#8be9ff', 0.35);
      ctx.lineWidth = Math.max(1, (R * Math.PI * 2 / (n.frames.length / step)) * 1.3);
      ctx.beginPath(); ctx.moveTo(cx + Math.cos(a) * r0, cy + Math.sin(a) * r0); ctx.lineTo(cx + Math.cos(a) * r1, cy + Math.sin(a) * r1); ctx.stroke();
      if (f.taps > 0 && i % (step * 6) === 0) CC.glow(ctx, cx + Math.cos(a) * (r1 + R * 0.03), cy + Math.sin(a) * (r1 + R * 0.03), R * 0.006 * Math.sqrt(f.taps), '#ffffff', 0.5);
    }
    // Pulse line
    ctx.strokeStyle = 'rgba(255,90,122,0.8)'; ctx.lineWidth = 2;
    ctx.beginPath();
    let pen = false;
    for (let i = 0; i < n.frames.length; i += step) {
      const f = n.frames[i];
      if (!f.bpm) { pen = false; continue; }
      const a = ang(f.t), rr = R * (0.24 + (f.bpm - 50) / 150 * 0.08);
      const x = cx + Math.cos(a) * rr, y = cy + Math.sin(a) * rr;
      if (pen) ctx.lineTo(x, y); else ctx.moveTo(x, y);
      pen = true;
    }
    ctx.stroke();
    // Peak marker
    const pa = ang(n.peak.t);
    CC.glow(ctx, cx + Math.cos(pa) * R * 1.0, cy + Math.sin(pa) * R * 1.0, R * 0.05, '#ffd36b', 0.9);
    ctx.globalCompositeOperation = 'source-over';
    // Centre: moon at the start of the night + the headline numbers.
    CCSky.drawMoon(ctx, cx, cy - R * 0.1, R * 0.07, Astro.moonPhase(new Date(n.t0)));
    const venue = (n.meta.venue && n.meta.venue.name) || '';
    CC.text(ctx, venue, cx, cy + R * 0.03, R * 0.045, '#fff', 'center', 700);
    CC.text(ctx, new Date(n.t0).toLocaleDateString(undefined, { weekday: 'long', month: 'long', day: 'numeric' }), cx, cy + R * 0.09, R * 0.03, 'rgba(255,255,255,0.7)', 'center', 500);
    CC.text(ctx, `Peak at ${new Date(n.peak.t).toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })}`, cx, cy + R * 0.15, R * 0.028, '#ffd36b', 'center', 600);
    // Legend & facts along the bottom
    const facts = [`${n.maxN} phones at most`, fmtDur(n.span)];
    if (n.constellations) facts.push(`${n.constellations} constellations`);
    if (n.peakBpm) facts.push(`pulse up to ${Math.round(n.peakBpm)}`);
    if (n.topChord) facts.push(`the room sang ${n.topChord[0]}`);
    if (n.topSign != null) facts.push(`most common sign: ${Astro.SIGNS[n.topSign]}`);
    CC.text(ctx, facts.join('  ·  '), cx, H * 0.97, Math.min(W, H) * 0.02, 'rgba(255,255,255,0.65)', 'center', 500);
    CC.text(ctx, 'THE SHAPE OF THE NIGHT', cx, H * 0.095, Math.min(W, H) * 0.022, 'rgba(255,255,255,0.5)', 'center', 600);
    const used = Object.entries(MODE_COL).filter(([m]) => n.frames.some((f) => f.mode === m));
    const lstep = H * 0.13;
    let lx = cx - (used.length * lstep) / 2;
    for (const [m, c] of used) {
      ctx.fillStyle = c; ctx.fillRect(lx, H * 0.92, H * 0.012, H * 0.012);
      CC.text(ctx, m, lx + H * 0.02, H * 0.926, H * 0.014, 'rgba(255,255,255,0.6)', 'left', 500);
      lx += lstep;
    }
  }

  // ---------- time-lapse ----------
  function initLapse() {
    lapse.parts = [];
    for (let i = 0; i < 2500; i++) lapse.parts.push({ x: Math.random() * W, y: Math.random() * H, l: Math.random() * 5 });
    ctx.fillStyle = '#000'; ctx.fillRect(0, 0, W, H);
  }
  function frameLapse(dt) {
    const n = night;
    const tNight = n.t0 + lapse.i;
    let fi = Math.floor(lapse.i / Math.max(1, n.span) * (n.frames.length - 1));
    fi = Math.max(0, Math.min(n.frames.length - 1, fi));
    const f = n.frames[fi];
    CC.fadeCanvas(ctx, W, H, 0.08);
    ctx.globalCompositeOperation = 'lighter';
    const col = MODE_COL[f.mode] || '#8be9ff';
    const t = performance.now() / 1000;
    const sp = (0.6 + f.e * 3) * Math.min(W, H) / 900;
    const bias = Math.atan2(f.ty, f.tx), bm = Math.min(1, Math.hypot(f.tx, f.ty));
    ctx.strokeStyle = CC.withAlpha(col, 0.12 + f.e * 0.3);
    ctx.lineWidth = 1.2;
    const alive = Math.floor(lapse.parts.length * Math.min(1, 0.15 + f.n / n.maxN));
    for (let i = 0; i < alive; i++) {
      const p = lapse.parts[i];
      const a = Noise.noise3(p.x * 0.0015, p.y * 0.0015, t * 0.15) * 7;
      const nx = p.x + (Math.cos(a) * (1 - bm * 0.6) + Math.cos(bias) * bm * 0.6) * sp;
      const ny = p.y + (Math.sin(a) * (1 - bm * 0.6) + Math.sin(bias) * bm * 0.6) * sp;
      ctx.beginPath(); ctx.moveTo(p.x, p.y); ctx.lineTo(nx, ny); ctx.stroke();
      p.x = nx; p.y = ny; p.l -= dt;
      if (p.l < 0 || nx < 0 || ny < 0 || nx > W || ny > H) { p.x = Math.random() * W; p.y = Math.random() * H; p.l = 2 + Math.random() * 4; }
    }
    ctx.globalCompositeOperation = 'source-over';
    CC.text(ctx, new Date(tNight).toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' }), W * 0.05, H * 0.9, H * 0.06, '#fff', 'left', 700);
    CC.text(ctx, `${f.n} phones · ${f.mode}`, W * 0.05, H * 0.95, H * 0.025, 'rgba(255,255,255,0.65)', 'left', 500);
    lapse.i += dt * 1000 * lapse.speed;
    document.querySelector('#scrub div').style.width = Math.min(100, lapse.i / n.span * 100) + '%';
    if (lapse.i > n.span) { lapse.playing = false; if (recorder) recorder.stop(); }
  }

  function draw() {
    if (!night) {
      ctx.fillStyle = '#000'; ctx.fillRect(0, 0, W, H);
      CC.text(ctx, 'Pick a night from the list, or open the demo.', W / 2, H / 2, Math.min(W, H) * 0.03, 'rgba(255,255,255,0.7)');
      return;
    }
    document.getElementById('scrub').style.display = view === 'lapse' ? 'block' : 'none';
    if (view === 'poster') drawPoster();
  }

  let last = performance.now();
  function loop(t) {
    const dt = Math.max(0, Math.min(0.1, (t - last) / 1000)); last = t;
    if (night && view === 'lapse' && lapse.playing) frameLapse(dt);
    requestAnimationFrame(loop);
  }
  requestAnimationFrame(loop);

  function setView(v) {
    view = v;
    document.getElementById('vPoster').classList.toggle('on', v === 'poster');
    document.getElementById('vLapse').classList.toggle('on', v === 'lapse');
    if (v === 'lapse' && night) { initLapse(); lapse.i = 0; lapse.playing = true; lapse.speed = Math.max(60, night.span / 1000 / 90); }
    draw();
  }
  document.getElementById('vPoster').onclick = () => setView('poster');
  document.getElementById('vLapse').onclick = () => setView('lapse');
  document.getElementById('scrub').onclick = (e) => { if (!night) return; lapse.i = (e.offsetX / e.currentTarget.clientWidth) * night.span; };
  document.getElementById('png').onclick = () => {
    if (!night) return;
    if (view !== 'poster') setView('poster');
    canvas.toBlob((b) => download(b, `shape-of-the-night-${(night.name || 'demo').replace('.jsonl', '')}.png`));
  };
  let recorder = null;
  document.getElementById('webm').onclick = () => {
    if (!night || !window.MediaRecorder) { msg('This browser cannot record video.'); return; }
    setView('lapse');
    const chunks = [];
    recorder = new MediaRecorder(canvas.captureStream(30), { mimeType: MediaRecorder.isTypeSupported('video/webm;codecs=vp9') ? 'video/webm;codecs=vp9' : 'video/webm' });
    recorder.ondataavailable = (e) => chunks.push(e.data);
    recorder.onstop = () => { download(new Blob(chunks, { type: 'video/webm' }), `night-time-lapse-${(night.name || 'demo').replace('.jsonl', '')}.webm`); recorder = null; msg('Saved the time-lapse video.'); };
    recorder.start();
    msg('Recording… it saves itself at the end of the night.');
  };
  function download(blob, name) { const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 5000); }
  function fmtDur(ms) { const total = Math.round(ms / 60000), h = Math.floor(total / 60), m = total % 60; return h ? (m ? `${h} h ${m} min` : `${h} h`) : `${m} min`; }

  resize();
  if (q.get('demo')) { document.getElementById('pick').value = 'demo'; load('demo').then(() => setView(view)); }
  window.__replay = { setView, get night() { return night; } };
})();
