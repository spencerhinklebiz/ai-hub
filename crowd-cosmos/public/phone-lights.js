/* global LightFX, ClockSync, Mapper, Beacon, CCPhone */
// Turns this phone into one light in the crowd. The desk sends a cue ("a wave, this colour, starting
// at this moment"); this phone works out its own colour from its spot in the room, many times a second,
// on a clock kept in step with the server. It also runs the moments: votes, golden ticket, duets,
// keepsakes, and sending a word to the screen.
(function () {
  const $ = (id) => document.getElementById(id);
  const q = new URLSearchParams(location.search);
  const demo = q.get('demo') === 'lights';
  const P = window.CCPhone || { id: 'demo', on() {}, send() {}, toast() {}, buzz() {}, profile: {} };
  const clock = new ClockSync.ClockSync();
  const guard = new LightFX.FlashGuard();
  const layer = $('lightLayer'), canvas = $('lightCanvas'), cx = canvas.getContext('2d');

  const me = { x: 0.5, y: 0.5, h: LightFX.hashString(P.id || 'x'), calm: false, vote: null, px: [0, 0, 0] };
  let node = null, cue = { fx: 'black', t0: 0 }, prev = null, show = null, epoch = 0;
  let mapping = null, duet = null, vote = null, hidden = false, hiddenUntil = 0, toldBrightness = false;
  let lostAt = 0;

  // ---------- settings ----------
  const prefs = JSON.parse(localStorage.getItem('cc.lights') || '{}');
  function savePrefs() { localStorage.setItem('cc.lights', JSON.stringify(prefs)); P.send({ type: 'prefs', calm: !!prefs.calm, torch: !!torch }); }
  $('sCalm').checked = !!prefs.calm;
  $('sCalm').onchange = (e) => { prefs.calm = me.calm = e.target.checked; savePrefs(); };
  me.calm = !!prefs.calm;

  // ---------- socket ----------
  let pingTimer = null;
  P.on((m) => {
    switch (m.type) {
      case '_open': {
        lostAt = 0;
        if (P.profile && P.profile.calm) { prefs.calm = me.calm = true; $('sCalm').checked = true; }
        savePrefs();
        let n = 0;
        clearInterval(pingTimer);
        const ping = () => P.send({ type: 'clock', c: Date.now() });
        ping();
        pingTimer = setInterval(() => { ping(); if (++n === 8) { clearInterval(pingTimer); pingTimer = setInterval(ping, 3000); } }, 200);
        break;
      }
      case '_close': lostAt = Date.now(); break;
      case 'hello': epoch = m.epoch || 0; break;
      case 'clock': clock.add(m.c, m.s, Date.now()); break;
      case 'node': node = m; placeMe(); break;
      case 'cue': setCue(m.cue, m.prev); break;
      case 'px': me.px = m.c; break;
      case 'show': show = m.show; break;
      case 'map': startMapping(m); break;
      case 'golden': showGolden(m); break;
      case 'vote': showVote(m.vote); break;
      case 'voteEnd': endVote(m); break;
      case 'duet': startDuet(m); break;
      case 'duetWaiting': if (duet) { duet.waiting = true; renderDuet(); } break;
      case 'duetDone': duetDone(); break;
      case 'duetCancelled': if (duet) { duet = null; closeOverlay(); P.toast('Your twin left the show. Maybe next time.'); } break;
      case 'keepsake': showKeepsake(m.data); break;
      case 'signupAck': $('suMsg') && ($('suMsg').textContent = m.ok ? 'You\'re on the list. Thank you!' : 'That email didn\'t look right.'); break;
      case 'textAck': onTextAck(m); break;
      case 'text': showBanner(m.text, m.color); break;
      default: break;
    }
  });

  function placeMe() {
    const p = P.profile && P.profile.pos;
    const pos = node && (node.mapped || node.zone || !p) ? node.pos : p;
    if (pos) { me.x = pos.x; me.y = pos.y; }
  }

  function setCue(c, p) {
    prev = p || cue;
    cue = c;
    if (c.fx !== 'black' && !toldBrightness && !demo) { toldBrightness = true; P.toast('Your phone is a light now. Turn your screen brightness up and hold it high.'); }
    if (c.fx === 'swarm') startSwarm(); else stopSwarm();
    $('lightLabel').textContent = c.label ? c.label : '';
  }

  // If the network drops, keep following the show file (if one is playing) on our own clock.
  function activeCue() {
    if (show && lostAt && Date.now() - lostAt > 2000) {
      const t = clock.now();
      let pick = null;
      for (const c of show.cues) if (show.start + c.at * 1000 <= t) pick = c;
      if (pick) return Object.assign({}, pick, { t0: show.start + pick.at * 1000 });
    }
    return cue;
  }

  // ---------- drawing ----------
  let W = 0, H = 0;
  function resize() { const d = Math.min(2, devicePixelRatio || 1); W = canvas.width = innerWidth * d; H = canvas.height = innerHeight * d; }
  addEventListener('resize', resize);
  resize();

  let tilt = 0;
  addEventListener('deviceorientation', (e) => { if (e.gamma != null) tilt = tilt * 0.8 + (e.gamma / 45) * 0.2; });

  function frame() {
    requestAnimationFrame(frame);
    const t = clock.now();
    const c = activeCue();
    let showLayer = !hidden && (c.fx !== 'black' || mapping);
    if (hidden && Date.now() > hiddenUntil && c.fx !== 'black') { hidden = false; showLayer = true; }
    layer.classList.toggle('hidden', !showLayer);
    if (!showLayer) { setTorch(false); return; }

    if (mapping) { drawMapping(t); return; }
    let col = LightFX.blendedColor(prev, c, me, t);
    col = guard.filter(col, t);
    if (c.fx === 'lighter') drawFlame(col, t);
    else { cx.fillStyle = `rgb(${col[0] | 0},${col[1] | 0},${col[2] | 0})`; cx.fillRect(0, 0, W, H); }
    if (duet && !duet.done) drawDuetBlink(t);
    setTorch(LightFX.torchAt(c, me, t));
  }
  requestAnimationFrame(frame);

  function drawFlame(col, t) {
    cx.fillStyle = '#050208';
    cx.fillRect(0, 0, W, H);
    const s = t / 1000;
    const bx = W / 2 + tilt * W * 0.12, by = H * 0.72;
    for (let i = 0; i < 4; i++) {
      const k = 1 - i * 0.22;
      const sway = Math.sin(s * 3.1 + i) * W * 0.02 - tilt * W * 0.08 * (1 - k);
      const g = cx.createRadialGradient(bx + sway, by - H * 0.12 * (1 - k), 0, bx + sway, by - H * 0.1, H * 0.32 * k);
      const a = 0.85 * k;
      g.addColorStop(0, `rgba(255,${200 + i * 12},${120 + i * 30},${a})`);
      g.addColorStop(0.4, `rgba(${col[0] | 0},${col[1] | 0},${col[2] | 0},${a * 0.7})`);
      g.addColorStop(1, 'rgba(0,0,0,0)');
      cx.fillStyle = g;
      cx.beginPath();
      cx.ellipse(bx + sway, by - H * 0.14, W * 0.16 * k, H * 0.3 * k, -tilt * 0.3, 0, Math.PI * 2);
      cx.fill();
    }
    cx.fillStyle = '#2a1d14';
    cx.fillRect(bx - W * 0.06, by + H * 0.06, W * 0.12, H * 0.3);
  }

  // ---------- flashlight (Android Chrome can switch it from a web page; iPhones flash the screen instead) ----------
  let torch = null, torchOn = false, torchBusy = false;
  $('sTorch').onchange = async (e) => {
    if (!e.target.checked) { stopTorch(); return; }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' } });
      const track = stream.getVideoTracks()[0];
      const caps = track.getCapabilities ? track.getCapabilities() : {};
      if (!caps.torch) { stream.getTracks().forEach((x) => x.stop()); e.target.checked = false; P.toast('This browser can\'t switch the flashlight. Your screen will flash instead.'); return; }
      torch = { stream, track };
      savePrefs();
    } catch (err) { e.target.checked = false; P.toast('The flashlight needs camera permission and a secure (https) link.'); }
  };
  if (navigator.mediaDevices && /Android/i.test(navigator.userAgent)) $('sTorchRow').classList.remove('hidden');
  function setTorch(on) {
    if (!torch || on === torchOn || torchBusy) return;
    torchBusy = true;
    torch.track.applyConstraints({ advanced: [{ torch: on }] }).then(() => { torchOn = on; }).catch(() => {}).finally(() => { torchBusy = false; });
  }
  function stopTorch() { if (torch) { torch.stream.getTracks().forEach((x) => x.stop()); torch = null; torchOn = false; savePrefs(); } }

  // ---------- sync to the PA ----------
  let mic = null;
  $('sSound').onchange = async (e) => {
    if (!e.target.checked) { if (mic) { mic.stop(); mic = null; } $('sStatus').textContent = ''; return; }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false } });
      const ctx = new (window.AudioContext || window.webkitAudioContext)();
      const src = ctx.createMediaStreamSource(stream);
      const proc = ctx.createScriptProcessor(2048, 1, 1);
      const dec = new Beacon.Decoder(ctx.sampleRate);
      const silent = ctx.createGain(); silent.gain.value = 0;
      src.connect(proc); proc.connect(silent); silent.connect(ctx.destination);
      let heard = 0;
      $('sStatus').textContent = 'Listening for the show\'s timecode…';
      proc.onaudioprocess = (ev) => {
        const end = Date.now() - (ctx.baseLatency || 0) * 1000;
        for (const h of dec.push(ev.inputBuffer.getChannelData(0), end)) {
          heard++;
          // The packet for show second S starts exactly at show time S.
          const offset = epoch + h.second * 1000 - h.at;
          if (!P.connected || clock.error > 30) clock.set(offset);
          $('sStatus').textContent = `In sync with the music (${heard} timecodes heard).`;
        }
      };
      mic = { stop: () => { proc.disconnect(); stream.getTracks().forEach((x) => x.stop()); ctx.close(); } };
    } catch (err) { e.target.checked = false; P.toast('Syncing to the music needs the mic and a secure (https) link.'); }
  };

  // ---------- options sheet ----------
  layer.addEventListener('click', () => { $('sheet').classList.toggle('hidden'); });
  $('sHide').onclick = () => { hidden = true; hiddenUntil = Date.now() + 20000; $('sheet').classList.add('hidden'); P.toast('Lights off for 20 seconds. They come back on by themselves.'); };
  $('sWord').onclick = () => { $('sheet').classList.add('hidden'); openWord(); };

  // ---------- camera mapping: blink our number for the stage camera ----------
  function startMapping(m) {
    mapping = { idx: m.idx, t0: m.t0, plan: m.plan };
    $('sheet').classList.add('hidden');
    P.toast('Hold your phone up with the screen facing the stage for a few seconds.');
    P.buzz([40, 60, 40]);
  }
  function drawMapping(t) {
    const m = mapping;
    const f = Math.floor((t - m.t0) / m.plan.frameMs);
    if (f >= m.plan.frames + 2) { mapping = null; P.toast('Thanks! The show knows where you are now.'); return; }
    const on = f >= 0 && f < m.plan.frames && Mapper.frameOn(m.idx, f, m.plan);
    cx.fillStyle = f < 0 ? '#111' : on ? '#fff' : '#000';
    cx.fillRect(0, 0, W, H);
    if (f < 0) { cx.fillStyle = '#888'; cx.font = `${W * 0.06}px system-ui`; cx.textAlign = 'center'; cx.fillText('Screen to the stage…', W / 2, H / 2); }
  }

  // ---------- golden ticket ----------
  function showGolden(m) {
    P.buzz([100, 80, 100, 80, 300]);
    openOverlay('golden', `<div style="font-size:70px">✦</div><h2>You've got the golden ticket</h2><p>${esc(m.note)}</p><div class="codeBig">${esc(m.code)}</div><p>Show this code to the crew.</p><button id="gClose" class="ghost">Close</button>`);
    $('gClose').onclick = closeOverlay;
  }

  // ---------- votes ----------
  function showVote(v) {
    vote = v;
    me.vote = null;
    $('voteQ').textContent = v.question;
    const box = $('voteOpts');
    box.innerHTML = '';
    v.options.forEach((o, i) => {
      const b = document.createElement('button');
      b.textContent = o.label;
      b.style.background = o.color;
      b.onclick = () => { me.vote = i; P.send({ type: 'vote', id: v.id, choice: i }); P.buzz(15); [...box.children].forEach((x, j) => x.classList.toggle('mine', j === i)); };
      box.appendChild(b);
    });
    $('voteBox').classList.remove('hidden');
  }
  function endVote(m) {
    $('voteBox').classList.add('hidden');
    if (vote && m.winner >= 0) P.toast(`The room picked ${m.options[m.winner].label}${me.vote === m.winner ? '. You called it!' : '.'}`);
    vote = null;
  }

  // ---------- duets ----------
  function startDuet(m) {
    duet = { id: m.id, mark: m.mark, color: m.color, pattern: m.pattern, t0: m.t0, hint: m.hint, waiting: false, done: false };
    P.buzz([60, 60, 60]);
    renderDuet();
  }
  function renderDuet() {
    const d = duet;
    openOverlay('', `<div class="mark" style="color:${d.color}">${esc(d.mark)}</div><h2>Find your twin</h2>
      <p>Someone ${d.hint.far ? 'across the room' : 'not far away'} has this same sign and the same blink. They're ${esc(d.hint.text)}.</p>
      <p class="small">Hold your phone up. When you find each other, both tap the button.</p>
      <button class="primary" id="dFound">${d.waiting ? 'Waiting for your twin to tap…' : 'We found each other!'}</button>
      <button class="ghost" id="dLater">Not now</button>`, 'rgba(5,6,14,0.55)');
    $('dFound').onclick = () => { P.send({ type: 'duetFound' }); P.buzz(20); };
    $('dLater').onclick = () => { closeOverlay(); };
  }
  function drawDuetBlink(t) {
    const step = Math.floor((t - duet.t0) / 250) % 8;
    if (duet.pattern[step] === '1' && !me.calm) { cx.fillStyle = duet.color; cx.globalAlpha = 0.85; cx.fillRect(0, 0, W, H); cx.globalAlpha = 1; }
  }
  function duetDone() {
    if (!duet) return;
    duet.done = true;
    P.buzz([80, 40, 80, 40, 200]);
    openOverlay('', `<div class="mark" style="color:${duet.color}">${esc(duet.mark)}</div><h2>You found each other</h2><p>Look up: the big screen is drawing a line between you.</p><button class="ghost" id="dClose">Close</button>`, `radial-gradient(circle, ${duet.color}, #05060d 70%)`);
    $('dClose').onclick = () => { closeOverlay(); duet = null; };
  }

  // ---------- keepsake ----------
  function showKeepsake(d) {
    const c = document.createElement('canvas');
    c.width = 1080; c.height = 1350;
    const g = c.getContext('2d');
    const bg = g.createLinearGradient(0, 0, 0, 1350); bg.addColorStop(0, '#0b0d26'); bg.addColorStop(1, '#03040b');
    g.fillStyle = bg; g.fillRect(0, 0, 1080, 1350);
    g.textAlign = 'center'; g.fillStyle = '#eef0ff';
    g.font = '700 64px system-ui, sans-serif'; g.fillText(d.title, 540, 130);
    g.font = '36px system-ui, sans-serif'; g.fillStyle = '#a7acd6'; g.fillText([d.venue, d.date].filter(Boolean).join(' · '), 540, 185);
    // The night's energy as a ring, starting at the top and going clockwise.
    const cxr = 540, cyr = 560, R = 270, e = d.energy.length ? d.energy : [0.2];
    // Early in a show there are only a few readings: spread each over its share of the ring.
    const spokes = Math.max(e.length, 180);
    g.lineWidth = 3;
    g.strokeStyle = 'rgba(120,130,220,0.25)'; g.beginPath(); g.arc(cxr, cyr, R, 0, Math.PI * 2); g.stroke();
    for (let i = 0; i < spokes; i++) {
      const v = e[Math.floor((i / spokes) * e.length)];
      const a = -Math.PI / 2 + (i / spokes) * Math.PI * 2, len = 30 + v * 150;
      const hue = 260 - v * 220;
      g.strokeStyle = `hsla(${hue},90%,65%,0.9)`;
      g.beginPath(); g.moveTo(cxr + Math.cos(a) * R, cyr + Math.sin(a) * R); g.lineTo(cxr + Math.cos(a) * (R + len), cyr + Math.sin(a) * (R + len)); g.stroke();
    }
    // The room, with you in it.
    g.strokeStyle = '#3a4170'; g.lineWidth = 2; g.strokeRect(cxr - 170, cyr - 120, 340, 240);
    g.fillStyle = '#6b74b8'; g.font = '24px system-ui'; g.fillText('stage', cxr, cyr - 132);
    if (d.you.pos) {
      const yx = cxr - 170 + d.you.pos.x * 340, yy = cyr - 120 + d.you.pos.y * 240;
      const rg = g.createRadialGradient(yx, yy, 0, yx, yy, 50); rg.addColorStop(0, '#fff'); rg.addColorStop(0.3, '#8be9ffcc'); rg.addColorStop(1, '#8be9ff00');
      g.fillStyle = rg; g.beginPath(); g.arc(yx, yy, 50, 0, Math.PI * 2); g.fill();
      g.fillStyle = '#eef0ff'; g.font = '600 26px system-ui'; g.fillText('you', yx, yy + 52);
    }
    const lines = [];
    if (d.you.minutes) lines.push(`${d.you.minutes} minute${d.you.minutes === 1 ? '' : 's'} in the show`);
    if (d.you.cues) lines.push(`${d.you.cues} light cues on your phone`);
    if (d.you.votes) lines.push(`${d.you.votes} vote${d.you.votes > 1 ? 's' : ''} cast`);
    if (d.you.constellations && d.you.constellations.length) lines.push(`Part of ${d.you.constellations[d.you.constellations.length - 1]}`);
    if (d.you.duet) lines.push('Found your twin');
    if (d.you.golden) lines.push('Golden ticket winner');
    if (d.peak) lines.push(`${d.peak} phones lit up the room`);
    g.fillStyle = '#eef0ff'; g.font = '40px system-ui';
    lines.slice(0, 6).forEach((l, i) => g.fillText(l, 540, 960 + i * 58));
    g.fillStyle = '#6b74b8'; g.font = '28px system-ui'; g.fillText('Crowd × Cosmos', 540, 1300);
    const url = c.toDataURL('image/png');
    openOverlay('', `<h2>Your night</h2><img src="${url}" alt="A poster of your night"><p class="small">Press and hold the picture to save it.</p>
      ${d.signups ? '<p>Want to hear about the next show?</p><input type="email" id="suEmail" placeholder="you@example.com" autocomplete="email"><label class="check"><input type="checkbox" id="suOk"> Yes, email me about future shows</label><button class="primary" id="suGo">Sign up</button><p class="small" id="suMsg"></p>' : ''}
      <button class="ghost" id="kClose">Close</button>`, 'rgba(3,4,11,0.96)');
    $('kClose').onclick = closeOverlay;
    if (d.signups) $('suGo').onclick = () => P.send({ type: 'signup', email: $('suEmail').value, consent: $('suOk').checked });
  }

  // ---------- send a word ----------
  function openWord() { $('wordBox').classList.remove('hidden'); setTimeout(() => $('wordText').focus(), 50); }
  $('wordBtn').onclick = openWord;
  $('wordCancel').onclick = () => $('wordBox').classList.add('hidden');
  $('wordSend').onclick = () => {
    const text = $('wordText').value.trim();
    if (!text) return;
    P.send({ type: 'text', text });
    $('wordSend').disabled = true;
    setTimeout(() => { $('wordSend').disabled = false; }, 1500);
  };
  function onTextAck(m) {
    if (m.ok) { $('wordBox').classList.add('hidden'); $('wordText').value = ''; P.toast(m.status === 'approved' ? 'Sent! Watch the screen.' : 'Sent! The crew will put the best ones on the screen.'); }
    else P.toast(`Not sent: ${m.reason || 'try again'}.`);
  }
  function showBanner(text, color) {
    const b = $('banner');
    b.textContent = text;
    b.style.background = color || '#5b6cff';
    b.classList.remove('hidden');
    clearTimeout(b._t);
    b._t = setTimeout(() => b.classList.add('hidden'), 6000);
  }

  // ---------- speaker swarm: this phone plays its part of the music ----------
  let swarm = null;
  function startSwarm() {
    const ctx = P.audio;
    if (!ctx || swarm) return;
    ctx.resume && ctx.resume();
    const out = ctx.createGain(); out.gain.value = 0.6; out.connect(ctx.destination);
    let lastStart = 0;
    const timer = setInterval(() => {
      const c = activeCue();
      if (c.fx !== 'swarm') return;
      // Look 250 ms ahead for this phone's next note, and schedule it on the audio clock.
      for (let dt = 0; dt <= 250; dt += 20) {
        const t = clock.now() + dt;
        const n = LightFX.swarmNote(c, me, t);
        if (!n || !n.on || n.start <= lastStart) continue;
        lastStart = n.start;
        const when = ctx.currentTime + Math.max(0, (n.start - clock.now()) / 1000);
        playNote(ctx, out, n, when);
      }
    }, 60);
    swarm = { timer, out };
  }
  function stopSwarm() { if (swarm) { clearInterval(swarm.timer); swarm.out.disconnect(); swarm = null; } }
  function playNote(ctx, out, n, when) {
    const env = ctx.createGain();
    env.connect(out);
    if (n.noise) {
      const len = Math.floor(ctx.sampleRate * 0.08), buf = ctx.createBuffer(1, len, ctx.sampleRate), d = buf.getChannelData(0);
      for (let i = 0; i < len; i++) d[i] = (Math.random() * 2 - 1) * (1 - i / len);
      const src = ctx.createBufferSource(); src.buffer = buf;
      const hp = ctx.createBiquadFilter(); hp.type = 'highpass'; hp.frequency.value = 5000;
      src.connect(hp); hp.connect(env);
      env.gain.setValueAtTime(n.vel * 0.5, when);
      src.start(when);
      return;
    }
    const hz = 440 * Math.pow(2, (n.midi - 69) / 12);
    const o = ctx.createOscillator(); o.type = n.dur > 2 ? 'sawtooth' : 'triangle'; o.frequency.value = hz;
    let last = o;
    if (n.dur > 2) { const lp = ctx.createBiquadFilter(); lp.type = 'lowpass'; lp.frequency.value = 900; o.connect(lp); last = lp; }
    last.connect(env);
    const a = n.dur > 2 ? 0.6 : 0.005;
    env.gain.setValueAtTime(0.0001, when);
    env.gain.exponentialRampToValueAtTime(n.vel * (n.dur > 2 ? 0.25 : 0.5), when + a);
    env.gain.exponentialRampToValueAtTime(0.0001, when + n.dur);
    o.start(when); o.stop(when + n.dur + 0.05);
  }

  // ---------- overlay helpers ----------
  function openOverlay(cls, html, bg) {
    const o = $('overlay');
    o.className = cls || '';
    o.style.background = bg || '';
    $('ovBody').innerHTML = html;
  }
  function closeOverlay() { $('overlay').className = 'hidden'; $('ovBody').innerHTML = ''; }
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])); }

  // ---------- demo (for previews without a server): this phone runs a cue list on its own ----------
  if (demo) {
    document.getElementById('welcome').classList.add('hidden');
    document.getElementById('live').classList.remove('hidden');
    me.x = +(q.get('x') || 0.3); me.y = +(q.get('y') || 0.4);
    const list = [
      { fx: 'wave', color: '#8be9ff', color2: '#05060d', dir: 'fb', period: 2.5, label: 'Wave to the back' },
      { fx: 'ring', color: '#b05bff', color2: '#05060d', speed: 0.6, label: 'Rings from the stage' },
      { fx: 'chase', colors: ['#ff5fa2', '#8be9ff', '#ffd23f'], bpm: 124, label: 'Chase' },
      { fx: 'rainbow', speed: 0.2, label: 'Rainbow' },
      { fx: 'lighter', color: '#ff9a3c', label: 'Lighters up' },
      { fx: 'sparkle', color: '#ffffff', rate: 5, density: 0.3, label: 'Sparkle' },
    ];
    let i = 0;
    const next = () => { setCue(Object.assign({ t0: Date.now(), fade: 600 }, list[i % list.length]), cue); i++; };
    next();
    setInterval(next, +(q.get('cueMs') || 6000));
  }
  window.__lights = { me, getCue: () => cue, clock };
})();
