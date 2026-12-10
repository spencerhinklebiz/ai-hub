/* global CCModes, CrowdLib, SimCrowd, CC */
(function () {
  const q = new URLSearchParams(location.search);
  const canvas = document.getElementById('c');
  const ctx = canvas.getContext('2d');
  const demoCount = q.has('demo') ? (+q.get('demo') || 60) : 0;
  const fixedMode = q.get('mode');
  if (q.get('ui') === '0') document.body.classList.add('noui');

  const env = {
    mode: fixedMode || 'crowd',
    venue: { lat: +(q.get('lat') || 34.0522), lon: +(q.get('lon') || -118.2437), name: q.get('venue') || 'Los Angeles' },
    audio: null,
    params: q,
    clockStart: Date.now(),
    // Sky time: real time unless ?time=ISO and/or ?speed=N (sky-seconds per real second).
    skySpeed: +(q.get('speed') || 1),
    skyEpoch: q.get('time') ? Date.parse(q.get('time')) : Date.now(),
  };
  env.skyNow = () => new Date(env.skyEpoch + (Date.now() - env.clockStart) * env.skySpeed);

  let state = CC.emptyState();
  let current = null, currentName = null, fade = 1, pendingName = null;

  // ---------- sizing ----------
  let W = 0, H = 0, DPR = 1;
  function resize() {
    DPR = Math.min(window.devicePixelRatio || 1, +(q.get('dpr') || 1.5));
    W = Math.floor(innerWidth * DPR); H = Math.floor(innerHeight * DPR);
    canvas.width = W; canvas.height = H;
    if (current && current.resize) current.resize(W, H, env);
  }
  addEventListener('resize', resize);
  resize();

  // ---------- modes ----------
  function switchTo(name) {
    if (!CCModes[name]) return;
    if (name === currentName && current) return;
    if (!current) { activate(name); return; }
    pendingName = name; // fade out, then activate
  }
  function activate(name) {
    if (current && current.stop) current.stop(env);
    current = CCModes[name];
    currentName = name;
    env.mode = name;
    current.init(W, H, env);
    if (env.audio && current.startAudio) current.startAudio(env);
    const cap = current.caption ? current.caption(env) : ['', ''];
    document.getElementById('caption').innerHTML = `<b>${cap[0]}</b>${cap[1]}`;
    fade = 0;
  }

  // ---------- data: server or local demo ----------
  if (demoCount) {
    const crowd = new CrowdLib.Crowd({ signHoldMs: 4000 });
    const sim = new SimCrowd.SimCrowd(demoCount, { seed: +(q.get('seed') || 7) });
    if ((fixedMode || 'crowd') === 'signs') crowd.startSignCycle(Date.now());
    setInterval(() => {
      const now = Date.now();
      for (const [id, msg] of sim.step(now)) crowd.input(id, msg, now);
      if (env.mode === 'signs' && !crowd.signCycle.active) crowd.startSignCycle(now);
      if (env.mode !== 'signs' && crowd.signCycle.active) crowd.stopSignCycle();
      state = crowd.tick(now);
      state.mode = env.mode;
    }, 50);
    document.getElementById('joinUrl').textContent = 'Demo crowd';
    document.getElementById('qr').src = '/qr.svg';
    document.getElementById('qr').onerror = function () { this.style.display = 'none'; };
    // Demo cycles through modes unless one is fixed.
    if (!fixedMode && q.get('cycle') !== '0') {
      const order = ['crowd', 'sky', 'heart', 'constellations', 'moon', 'chant', 'signs'];
      let i = 0;
      setInterval(() => { i = (i + 1) % order.length; switchTo(order[i]); }, +(q.get('cycleMs') || 40000));
    }
  } else {
    let retry = 0;
    const connect = () => {
      const ws = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws?role=screen`);
      ws.onopen = () => { retry = 0; };
      ws.onmessage = (e) => {
        const m = JSON.parse(e.data);
        if (m.type === 'state') state = m.state;
        if ((m.type === 'hello' || m.type === 'mode') && !fixedMode) switchTo(m.mode);
        if (m.type === 'hello' || m.type === 'venue') if (m.venue) { env.venue = m.venue; if (current && current.venueChanged) current.venueChanged(env); }
      };
      ws.onclose = () => setTimeout(connect, Math.min(5000, 300 * Math.pow(2, retry++)));
    };
    connect();
    fetch('/api/info').then((r) => r.json()).then((info) => {
      document.getElementById('joinUrl').textContent = info.joinUrl.replace(/^https?:\/\//, '');
      document.getElementById('qr').src = '/qr.svg?u=' + encodeURIComponent(info.joinUrl + '/');
    }).catch(() => {});
  }
  activate(fixedMode && CCModes[fixedMode] ? fixedMode : 'crowd');

  // ---------- audio ----------
  const soundBtn = document.getElementById('sound');
  soundBtn.addEventListener('click', () => {
    if (!env.audio) {
      env.audio = CC.makeAudio();
      if (current && current.startAudio) current.startAudio(env);
      soundBtn.textContent = 'Sound off';
    } else {
      const on = env.audio.master.gain.value < 0.01;
      env.audio.master.gain.setTargetAtTime(on ? 0.9 : 0, env.audio.ctx.currentTime, 0.1);
      soundBtn.textContent = on ? 'Sound off' : 'Sound on';
    }
  });
  if (q.get('ui') === '0') soundBtn.style.display = 'none';
  let cursorTimer = null;
  addEventListener('mousemove', () => { document.body.classList.add('cursor'); clearTimeout(cursorTimer); cursorTimer = setTimeout(() => document.body.classList.remove('cursor'), 2500); });
  addEventListener('keydown', (e) => {
    if (e.key === 'f') document.documentElement.requestFullscreen && document.documentElement.requestFullscreen();
    if (e.key === 'h') document.body.classList.toggle('noui');
    if (e.key === ']') env.skySpeed *= 4;
    if (e.key === '[') env.skySpeed = Math.max(1, env.skySpeed / 4);
    if (current && current.key) current.key(e.key, env);
  });

  // ---------- loop ----------
  let last = performance.now();
  const countEl = document.getElementById('count');
  let shownCount = -1;
  function loop(t) {
    const dt = Math.max(0, Math.min(0.1, (t - last) / 1000));
    last = t;
    if (current) current.frame(ctx, W, H, state, dt, env);
    if (current && current.audioFrame && env.audio) current.audioFrame(state, dt, env);
    if (pendingName) {
      fade -= dt * 2.2;
      if (fade <= 0) { const n = pendingName; pendingName = null; activate(n); }
    } else if (fade < 1) fade = Math.min(1, fade + dt * 1.2);
    if (fade < 1) { ctx.fillStyle = `rgba(0,0,0,${1 - Math.max(0, fade)})`; ctx.fillRect(0, 0, W, H); }
    if (state.count !== shownCount) { shownCount = state.count; countEl.textContent = state.count === 1 ? '1 phone in' : `${state.count} phones in`; }
    requestAnimationFrame(loop);
  }
  requestAnimationFrame(loop);
  window.__cc = { env, getState: () => state, switchTo };
})();
