/* global Astro, Signal */
(function () {
  const $ = (id) => document.getElementById(id);
  const MODE_COPY = {
    crowd: ['Move the room', 'Tilt and shake your phone. Everyone together steers the screen. Tap to send a ripple.', 'Tap anywhere'],
    sky: ["Tonight's sky, played", 'Every planet is a voice. Tap to add a spark to the sky.', 'Tap to add a spark'],
    heart: ['Heartbeat room', 'Share your heartbeat. The room beats at everyone\'s average pulse.', 'Tap the button below, then cover the back camera with a fingertip'],
    constellations: ['Make a constellation', 'Tap at the same moment as the people around you. Tap together and you become stars joined by light.', 'Count in with your friends: 3, 2, 1, tap'],
    moon: ['Under this moon', 'The real sky over the venue sets the mood. Shake your phone to stir it.', 'Shake or tap'],
    chant: ['Hum together', 'Hum any note. The room turns every voice into one chord.', 'Tap the button below and hum'],
    signs: ['Star signs', 'When your sign comes up on the screen, your phone lights up.', 'Watch the screen'],
    lights: ['Phone lights', 'Your phone is one of the lights in the room. Turn your brightness up and hold it high.', 'Hold your phone up'],
    words: ['Words from the crowd', 'Send a word and watch it join the cloud on the big screen.', 'Tap "Send a word" below'],
  };

  // ---------- welcome ----------
  const months = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
  months.forEach((m, i) => $('month').add(new Option(m, i + 1)));
  for (let d = 1; d <= 31; d++) $('day').add(new Option(d, d));
  const saved = JSON.parse(localStorage.getItem('cc.profile') || '{}');
  if (saved.month) $('month').value = saved.month;
  if (saved.day) $('day').value = saved.day;
  let pos = saved.pos || null;
  const map = $('map');
  function drawDot() {
    map.querySelectorAll('.dot').forEach((d) => d.remove());
    if (!pos) return;
    const d = document.createElement('div');
    d.className = 'dot';
    d.style.left = pos.x * 100 + '%';
    d.style.top = pos.y * 100 + '%';
    map.appendChild(d);
  }
  drawDot();
  map.addEventListener('pointerdown', (e) => {
    const r = map.getBoundingClientRect();
    pos = { x: (e.clientX - r.left) / r.width, y: (e.clientY - r.top) / r.height };
    drawDot();
  });

  let id = localStorage.getItem('cc.id');
  if (!id) { id = 'p' + Math.random().toString(36).slice(2, 12); localStorage.setItem('cc.id', id); }

  // A hook for the phone-lights layer (phone-lights.js): it listens to the same socket.
  const listeners = [];
  const qs = new URLSearchParams(location.search);
  const zone = /^\d{1,2}\.\d{1,2}\.\d{1,2}\.\d{1,2}$/.test(qs.get('z') || '') ? { z: qs.get('z'), zn: (qs.get('zn') || '').slice(0, 30) } : null;
  window.CCPhone = { id, zone, on: (fn) => listeners.push(fn), send: (o) => send(o), connected: false, profile: null, audio: null, toast: (t) => toast(t), buzz: (p) => buzz(p) };
  if (zone) {
    map.parentNode.insertBefore(Object.assign(document.createElement('p'), { textContent: zone.zn ? `You're in: ${zone.zn}` : 'Your spot in the room comes from the code you scanned.' }), map);
    map.previousElementSibling.previousElementSibling.classList.add('hidden');
    map.classList.add('hidden');
  }

  $('join').addEventListener('click', async () => {
    const profile = { month: +$('month').value || null, day: +$('day').value || null, pos, calm: $('calm').checked };
    localStorage.setItem('cc.profile', JSON.stringify(profile));
    window.CCPhone.profile = profile;
    // Tapping Join is the moment the browser lets this page make sound (for the speaker swarm).
    try { window.CCPhone.audio = new (window.AudioContext || window.webkitAudioContext)(); window.CCPhone.audio.resume(); } catch (e) { /* no audio */ }
    await askMotion();
    $('welcome').classList.add('hidden');
    $('live').classList.remove('hidden');
    if (profile.month && profile.day) {
      const s = Astro.sunSignFor(profile.month, profile.day);
      $('sign').textContent = Astro.SIGN_GLYPHS[s] + ' ' + Astro.SIGNS[s];
    }
    connect(profile);
    wakeLock();
  });

  // ---------- socket ----------
  let ws = null, mode = 'crowd', profile = null, retry = 0;
  function connect(p) {
    profile = p || profile;
    const scheme = location.protocol === 'https:' ? 'wss' : 'ws';
    const zq = zone ? `&z=${encodeURIComponent(zone.z)}&zn=${encodeURIComponent(zone.zn)}` : '';
    ws = new WebSocket(`${scheme}://${location.host}/ws?role=phone&id=${encodeURIComponent(id)}${zq}`);
    ws.onopen = () => {
      retry = 0;
      window.CCPhone.connected = true;
      listeners.forEach((fn) => fn({ type: '_open' }));
      $('status').textContent = 'Connected';
      if (profile.month && profile.day) send({ type: 'birthday', month: profile.month, day: profile.day });
      if (profile.pos && !zone) send({ type: 'pos', x: profile.pos.x, y: profile.pos.y });
    };
    ws.onmessage = (e) => {
      const m = JSON.parse(e.data);
      if (m.type === 'hello' || m.type === 'mode') setMode(m.mode);
      if (m.type === 'sign') onSign(m);
      if (m.type === 'constellation') { toast(`You're part of ${m.name}`); buzz([30, 40, 30]); glow(1); }
      listeners.forEach((fn) => fn(m));
    };
    ws.onclose = () => {
      window.CCPhone.connected = false;
      listeners.forEach((fn) => fn({ type: '_close' }));
      $('status').textContent = 'Reconnecting…';
      setTimeout(() => connect(), Math.min(8000, 500 * Math.pow(2, retry++)));
    };
  }
  const send = (o) => { if (ws && ws.readyState === 1) ws.send(JSON.stringify(o)); };

  function setMode(m) {
    mode = m;
    const c = MODE_COPY[m] || MODE_COPY.crowd;
    $('modeTitle').textContent = c[0];
    $('modeText').textContent = c[1];
    $('hint').textContent = c[2];
    $('humBtn').classList.toggle('hidden', m !== 'chant');
    $('heartBtn').classList.toggle('hidden', m !== 'heart');
    if (m !== 'chant') stopMic();
    if (m !== 'heart') stopCam();
    $('readout').textContent = '';
  }

  // ---------- tap ----------
  const pad = $('pad');
  pad.addEventListener('pointerdown', (e) => {
    const r = pad.getBoundingClientRect();
    const x = (e.clientX - r.left) / r.width, y = (e.clientY - r.top) / r.height;
    send({ type: 'tap', x, y });
    const rp = document.createElement('div');
    rp.className = 'ripple';
    rp.style.left = x * 100 + '%'; rp.style.top = y * 100 + '%';
    pad.appendChild(rp);
    setTimeout(() => rp.remove(), 900);
    pad.style.setProperty('--px', x * 100 + '%'); pad.style.setProperty('--py', y * 100 + '%');
    glow(0.5);
    buzz(12);
  });
  let glowLevel = 0.08;
  function glow(v) { glowLevel = Math.max(glowLevel, v); }
  setInterval(() => { glowLevel = Math.max(0.08, glowLevel * 0.9); pad.style.setProperty('--glow', glowLevel.toFixed(3)); }, 50);

  // ---------- motion ----------
  let tilt = { x: 0, y: 0 }, shake = 0, motionOk = false;
  async function askMotion() {
    try {
      if (typeof DeviceOrientationEvent !== 'undefined' && typeof DeviceOrientationEvent.requestPermission === 'function') {
        await DeviceOrientationEvent.requestPermission();
      }
      if (typeof DeviceMotionEvent !== 'undefined' && typeof DeviceMotionEvent.requestPermission === 'function') {
        await DeviceMotionEvent.requestPermission();
      }
    } catch (e) { /* user said no; taps still work */ }
    window.addEventListener('deviceorientation', (e) => {
      if (e.beta == null) return;
      motionOk = true;
      tilt = { x: clamp((e.gamma || 0) / 45, -1, 1), y: clamp(((e.beta || 0) - 40) / 45, -1, 1) };
    });
    window.addEventListener('devicemotion', (e) => {
      const a = e.acceleration || {};
      const mag = Math.hypot(a.x || 0, a.y || 0, a.z || 0);
      shake = Math.max(shake * 0.8, clamp(mag / 18, 0, 1));
    });
  }
  setInterval(() => {
    if (!motionOk && shake === 0) return;
    send({ type: 'motion', x: +tilt.x.toFixed(3), y: +tilt.y.toFixed(3), shake: +shake.toFixed(3) });
    shake *= 0.85;
  }, 100);

  // ---------- hum (mic) ----------
  let mic = null;
  $('humBtn').addEventListener('click', () => (mic ? stopMic() : startMic()));
  async function startMic() {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false } });
      const ctx = new (window.AudioContext || window.webkitAudioContext)();
      const src = ctx.createMediaStreamSource(stream);
      const an = ctx.createAnalyser();
      an.fftSize = 2048;
      src.connect(an);
      const buf = new Float32Array(an.fftSize);
      const timer = setInterval(() => {
        an.getFloatTimeDomainData(buf);
        const r = Signal.detectPitch(buf, ctx.sampleRate, { minRms: 0.015 });
        if (r.hz > 0 && r.confidence > 0.6) {
          const snap = Signal.snapToScale(r.hz, 2, 'minorPent');
          $('readout').textContent = snap.name;
          send({ type: 'pitch', hz: +r.hz.toFixed(1), confidence: +r.confidence.toFixed(2), level: +Math.min(1, r.rms * 8).toFixed(2) });
          glow(0.4);
        } else {
          $('readout').textContent = '';
          send({ type: 'pitch', hz: 0 });
        }
      }, 80);
      mic = { stream, ctx, timer };
      $('humBtn').textContent = 'Stop humming';
    } catch (e) {
      toast(micHelp(e));
    }
  }
  function stopMic() {
    if (!mic) return;
    clearInterval(mic.timer);
    mic.stream.getTracks().forEach((t) => t.stop());
    mic.ctx.close();
    mic = null;
    send({ type: 'pitch', hz: 0 });
    $('humBtn').textContent = 'Hum a note';
  }

  // ---------- heartbeat (camera + fingertip) ----------
  let cam = null;
  $('heartBtn').addEventListener('click', () => (cam ? stopCam() : startCam()));
  async function startCam() {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment', width: 160, height: 120, frameRate: 30 } });
      const track = stream.getVideoTracks()[0];
      try { await track.applyConstraints({ advanced: [{ torch: true }] }); } catch (e) { /* no torch on this phone */ }
      const video = $('cam');
      video.srcObject = stream;
      await video.play();
      const cv = $('camCanvas'), cx = cv.getContext('2d', { willReadFrequently: true });
      const samples = [];
      let running = true, lastEst = 0;
      const frame = () => {
        if (!running) return;
        cx.drawImage(video, 0, 0, cv.width, cv.height);
        const d = cx.getImageData(0, 0, cv.width, cv.height).data;
        let r = 0, g = 0;
        for (let i = 0; i < d.length; i += 4) { r += d[i]; g += d[i + 1]; }
        const n = d.length / 4;
        r /= n; g /= n;
        const finger = r > 60 && r > g * 1.6;
        const now = performance.now();
        if (finger) samples.push({ t: now, v: r }); else samples.length = 0;
        while (samples.length && now - samples[0].t > 10000) samples.shift();
        if (!finger) $('readout').textContent = '';
        $('hint').textContent = finger ? 'Hold still…' : 'Cover the back camera and flash with your fingertip';
        if (finger && now - lastEst > 1000 && samples.length > 120) {
          lastEst = now;
          const est = Signal.estimateBpm(samples);
          if (est.bpm && est.confidence > 0.3) {
            $('readout').textContent = Math.round(est.bpm) + ' ♥';
            send({ type: 'bpm', bpm: +est.bpm.toFixed(1), confidence: +est.confidence.toFixed(2) });
            buzz(20);
          }
        }
        (video.requestVideoFrameCallback ? video.requestVideoFrameCallback(frame) : requestAnimationFrame(frame));
      };
      frame();
      cam = { stream, stop: () => { running = false; } };
      $('heartBtn').textContent = 'Stop sharing';
    } catch (e) {
      toast(micHelp(e, 'camera'));
    }
  }
  function stopCam() {
    if (!cam) return;
    cam.stop();
    cam.stream.getTracks().forEach((t) => t.stop());
    cam = null;
    $('heartBtn').textContent = 'Share my heartbeat';
    $('hint').textContent = MODE_COPY.heart[2];
  }

  function micHelp(e, what) {
    what = what || 'microphone';
    if (!window.isSecureContext) return `Your phone only allows the ${what} on a secure (https) link. Ask the crew for the https address. Tapping still works.`;
    if (e && e.name === 'NotAllowedError') return `The ${what} is blocked. Allow it in your browser settings, then try again.`;
    return `The ${what} didn't start on this phone. Tapping still works.`;
  }

  // ---------- star sign flash ----------
  function onSign(m) {
    if (m.yours) {
      $('flashGlyph').textContent = Astro.SIGN_GLYPHS[m.sign];
      $('flashName').textContent = Astro.SIGNS[m.sign];
      $('flash').classList.remove('hidden');
      buzz([80, 60, 80]);
    } else {
      $('flash').classList.add('hidden');
    }
  }

  // ---------- helpers ----------
  let toastTimer = null;
  function toast(text) {
    const t = $('toast');
    t.textContent = text;
    t.style.opacity = 1;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { t.style.opacity = 0; }, 3500);
  }
  function buzz(p) { if (navigator.vibrate) try { navigator.vibrate(p); } catch (e) { /* ignore */ } }
  async function wakeLock() { try { if (navigator.wakeLock) await navigator.wakeLock.request('screen'); } catch (e) { /* ignore */ } }
  function clamp(v, a, b) { return Math.max(a, Math.min(b, v)); }
})();
