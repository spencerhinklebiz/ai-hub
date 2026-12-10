/* global CC, Astro, Signal */
// #2 Astro-synesthesia: the real sky as a light show and a drone choir.
// Each planet is a voice. Its zodiac sign picks the note, its distance picks the octave,
// aspects between planets become lines of light and soft bells when they go exact.
(function () {
  const BODIES = Astro.BODIES;
  // Moon high, outer planets low.
  const OCTAVE = { Moon: 5, Mercury: 5, Venus: 4, Sun: 4, Mars: 4, Jupiter: 3, Saturn: 3, Uranus: 2, Neptune: 2 };
  const WAVE = { Sun: 'triangle', Moon: 'sine', Mercury: 'sine', Venus: 'sine', Mars: 'sawtooth', Jupiter: 'triangle', Saturn: 'triangle', Uranus: 'sine', Neptune: 'sine' };
  // 12 signs -> D dorian degrees across ~2 octaves, so every sign has its own note and nothing clashes.
  const DORIAN = [0, 2, 3, 5, 7, 9, 10];
  const ROOT_MIDI = 26; // D1
  function signNoteMidi(sign, body) {
    const deg = DORIAN[sign % 7] + (sign >= 7 ? 12 : 0);
    return ROOT_MIDI + 12 * (OCTAVE[body] - 1) + deg;
  }

  let chart = null, asp = [], lastCompute = 0, phase = null;
  let sparks = [], seen = new Map(), stars = [];
  const exactPrev = new Map();
  let voices = null, lastSkyDate = null;
  const posSmooth = {};

  function compute(env) {
    const d = env.skyNow();
    lastSkyDate = d;
    chart = Astro.chart(d);
    asp = Astro.aspects(chart);
    phase = Astro.moonPhase(d);
  }

  CCModes.sky = {
    caption: (env) => ["Tonight's sky, played", `Every planet is a voice. Lines are the angles between them, right now over ${env.venue.name}.`],
    init(W, H, env) {
      compute(env);
      stars = [];
      for (let i = 0; i < 400; i++) stars.push({ x: Math.random(), y: Math.random(), r: Math.random() * 1.4 + 0.2, tw: Math.random() * 6 });
      sparks = []; seen = new Map();
      for (const b of BODIES) posSmooth[b] = null;
    },
    stop() { stopVoices(); },
    key(k, env) { if (k === 'r') { env.skyEpoch = Date.now(); env.clockStart = Date.now(); env.skySpeed = 1; } },
    frame(ctx, W, H, s, dt, env) {
      const now = performance.now();
      if (now - lastCompute > (env.skySpeed > 1 ? 50 : 1000)) { compute(env); lastCompute = now; }
      const cx = W / 2, cy = H / 2, R = Math.min(W, H) * 0.42;
      const energy = s.energy || 0;
      // Background
      ctx.globalCompositeOperation = 'source-over';
      const bg = ctx.createRadialGradient(cx, cy, 0, cx, cy, Math.max(W, H) * 0.7);
      bg.addColorStop(0, '#0b0d22'); bg.addColorStop(1, '#010103');
      ctx.fillStyle = bg; ctx.fillRect(0, 0, W, H);
      const t = now / 1000;
      for (const st of stars) {
        ctx.fillStyle = `rgba(220,225,255,${0.25 + 0.35 * Math.sin(t * 0.8 + st.tw) ** 2})`;
        ctx.fillRect(st.x * W, st.y * H, st.r * W / 1500, st.r * W / 1500);
      }
      // Rotation: the wheel turns slowly so the Ascendant-ish point sits at the left, like a chart.
      const rot = Math.PI; // Aries 0° at the left (9 o'clock), counter-clockwise like a chart wheel.
      const angOf = (lon) => rot - lon * Math.PI / 180;

      // Zodiac ring
      ctx.lineWidth = Math.max(1, W / 1600);
      for (let i = 0; i < 12; i++) {
        const a0 = angOf(i * 30), a1 = angOf((i + 1) * 30);
        const col = CC.ELEMENT_COLORS[CC.signElement(i)];
        const sunHere = chart && chart.Sun.sign === i;
        ctx.strokeStyle = CC.withAlpha(col, sunHere ? 0.8 : 0.32);
        ctx.lineWidth = (sunHere ? 3 : 1.5) * W / 1600;
        ctx.beginPath(); ctx.arc(cx, cy, R * 1.08, a1, a0); ctx.stroke();
        ctx.strokeStyle = 'rgba(255,255,255,0.08)';
        ctx.beginPath(); ctx.moveTo(cx + Math.cos(a0) * R * 1.0, cy + Math.sin(a0) * R * 1.0); ctx.lineTo(cx + Math.cos(a0) * R * 1.14, cy + Math.sin(a0) * R * 1.14); ctx.stroke();
        const am = angOf(i * 30 + 15);
        CC.text(ctx, Astro.SIGN_GLYPHS[i] + '︎', cx + Math.cos(am) * R * 1.16, cy + Math.sin(am) * R * 1.16, R * 0.065, CC.withAlpha(col, sunHere ? 1 : 0.6));
      }

      if (!chart) return;
      // Planet positions (rings by body so conjunctions don't overlap)
      const pts = {};
      BODIES.forEach((b, i) => {
        const p = chart[b];
        const rr = R * (0.94 - (i % 3) * 0.075);
        const a = angOf(p.lon);
        const target = { x: cx + Math.cos(a) * rr, y: cy + Math.sin(a) * rr };
        const sm = posSmooth[b];
        pts[b] = sm && env.skySpeed <= 1 ? { x: CC.approach(sm.x, target.x, 4, dt), y: CC.approach(sm.y, target.y, 4, dt) } : target;
        posSmooth[b] = pts[b];
      });

      // Aspect lines
      ctx.globalCompositeOperation = 'lighter';
      const ASP_COL = { conjunction: '#ffffff', sextile: '#7ff0d0', trine: '#7b9cff', square: '#ff6a5a', opposition: '#ffb36b' };
      for (const a of asp) {
        const p1 = pts[a.a], p2 = pts[a.b];
        const pulse = 0.55 + 0.45 * Math.sin(t * (1 + a.strength * 3) + a.orb);
        const alpha = (0.12 + 0.55 * a.strength) * pulse * (0.7 + energy * 0.6);
        ctx.strokeStyle = CC.withAlpha(ASP_COL[a.type], alpha);
        ctx.lineWidth = (1 + a.strength * 3) * W / 1600;
        ctx.beginPath(); ctx.moveTo(p1.x, p1.y);
        // Bow lines inward slightly so they read as light, not geometry.
        ctx.quadraticCurveTo(cx + (p1.x + p2.x - 2 * cx) * 0.15, cy + (p1.y + p2.y - 2 * cy) * 0.15, p2.x, p2.y);
        ctx.stroke();
        // Bell when an aspect is at its tightest (orb stops shrinking).
        const key = a.a + a.b + a.type;
        const prev = exactPrev.get(key);
        if (prev != null && prev.orb < a.orb && prev.falling && a.orb < 1.5 && env.audio) {
          const midi = signNoteMidi(chart[a.a].sign, a.a) + 12;
          CC.chime(env.audio, Signal.midiToHz(midi), 0.08 + 0.1 * a.strength, (p1.x - cx) / R * 0.6);
        }
        exactPrev.set(key, { orb: a.orb, falling: prev ? a.orb < prev.orb : false });
      }

      // Planets
      BODIES.forEach((b) => {
        const p = chart[b], pt = pts[b];
        const col = CC.PLANET_COLORS[b];
        const size = R * (b === 'Sun' ? 0.06 : b === 'Moon' ? 0.05 : 0.035) * (1 + energy * 0.35);
        CC.glow(ctx, pt.x, pt.y, size * 3, col, 0.5 + 0.2 * Math.sin(t * 2 + p.lon));
        CC.glow(ctx, pt.x, pt.y, size, '#ffffff', 0.9);
        ctx.globalCompositeOperation = 'source-over';
        CC.text(ctx, Astro.GLYPHS[b] + '︎' + (p.retrograde ? ' ℞' : ''), pt.x, pt.y - size * 2.2, R * 0.045, CC.withAlpha(col, 0.95));
        ctx.globalCompositeOperation = 'lighter';
      });

      // Crowd taps become sparks thrown off the nearest planet.
      for (const r of CC.newRipples(s, seen)) {
        const tapAng = Math.atan2(r.y - 0.5, r.x - 0.5);
        let best = BODIES[0], bd = Infinity;
        for (const b of BODIES) { const pa = Math.atan2(pts[b].y - cy, pts[b].x - cx); const dd = Math.abs(Math.atan2(Math.sin(pa - tapAng), Math.cos(pa - tapAng))); if (dd < bd) { bd = dd; best = b; } }
        for (let k = 0; k < 6; k++) sparks.push({ x: pts[best].x, y: pts[best].y, vx: (Math.random() - 0.5) * R * 0.6, vy: (Math.random() - 0.5) * R * 0.6, a: 1, c: CC.PLANET_COLORS[best] });
      }
      for (let i = sparks.length - 1; i >= 0; i--) {
        const sp = sparks[i];
        sp.x += sp.vx * dt; sp.y += sp.vy * dt; sp.a -= dt * 0.8;
        if (sp.a <= 0) { sparks.splice(i, 1); continue; }
        CC.glow(ctx, sp.x, sp.y, R * 0.02, sp.c, sp.a);
      }

      // Centre: the Moon's phase and the sky time.
      ctx.globalCompositeOperation = 'source-over';
      drawMoon(ctx, cx, cy, R * 0.16, phase);
      const d = lastSkyDate;
      const timeStr = d.toLocaleString(undefined, { weekday: 'short', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
      CC.text(ctx, timeStr + (env.skySpeed > 1 ? `  ·  ${speedLabel(env.skySpeed)}` : ''), cx, cy + R * 0.27, R * 0.04, 'rgba(230,232,255,0.75)', 'center', 500);
      CC.text(ctx, `${phase.name} · ${Math.round(phase.illumination * 100)}%`, cx, cy + R * 0.34, R * 0.035, 'rgba(230,232,255,0.55)', 'center', 500);
      const tight = asp.slice().sort((a, b) => a.orb - b.orb)[0];
      if (tight) CC.text(ctx, `${tight.a} ${tight.glyph} ${tight.b}`, cx, cy - R * 0.28, R * 0.045, 'rgba(255,255,255,0.8)');
    },

    startAudio(env) { startVoices(env); },
    audioFrame(s, dt, env) {
      if (!voices || !chart) return;
      const a = env.audio, tNow = a.ctx.currentTime;
      const aspBoost = {};
      for (const x of asp) { aspBoost[x.a] = (aspBoost[x.a] || 0) + x.strength; aspBoost[x.b] = (aspBoost[x.b] || 0) + x.strength; }
      for (const b of BODIES) {
        const v = voices[b], p = chart[b];
        const midi = signNoteMidi(p.sign, b) + (p.degree / 30) * 0.0; // stay on the note; glide happens on sign change
        v.osc.frequency.setTargetAtTime(Signal.midiToHz(midi), tNow, 0.4);
        v.osc2.frequency.setTargetAtTime(Signal.midiToHz(midi) * 1.004, tNow, 0.4);
        const base = b === 'Sun' || b === 'Moon' ? 0.07 : 0.045;
        v.gain.gain.setTargetAtTime(base * (0.5 + Math.min(1.5, aspBoost[b] || 0)), tNow, 0.6);
        // Retrograde planets wobble.
        v.lfoGain.gain.setTargetAtTime(p.retrograde ? Signal.midiToHz(midi) * 0.012 : Signal.midiToHz(midi) * 0.002, tNow, 0.5);
        v.filter.frequency.setTargetAtTime(600 + 3000 * (s.energy || 0), tNow, 0.3);
      }
    },
  };

  function startVoices(env) {
    if (voices) return;
    const { ctx, bus } = env.audio;
    voices = {};
    BODIES.forEach((b, i) => {
      const osc = ctx.createOscillator(); osc.type = WAVE[b];
      const osc2 = ctx.createOscillator(); osc2.type = 'sine';
      const lfo = ctx.createOscillator(); lfo.frequency.value = 0.15 + i * 0.07;
      const lfoGain = ctx.createGain(); lfoGain.gain.value = 0;
      lfo.connect(lfoGain); lfoGain.connect(osc.frequency); lfoGain.connect(osc2.frequency);
      const filter = ctx.createBiquadFilter(); filter.type = 'lowpass'; filter.frequency.value = 900; filter.Q.value = 0.7;
      const gain = ctx.createGain(); gain.gain.value = 0;
      let out = gain;
      if (ctx.createStereoPanner) { const pan = ctx.createStereoPanner(); pan.pan.value = (i / (BODIES.length - 1)) * 1.4 - 0.7; gain.connect(pan); out = pan; }
      osc.connect(filter); osc2.connect(filter); filter.connect(gain); out.connect(bus);
      osc.start(); osc2.start(); lfo.start();
      voices[b] = { osc, osc2, lfo, lfoGain, filter, gain };
    });
  }
  function stopVoices() {
    if (!voices) return;
    for (const v of Object.values(voices)) {
      try { v.gain.gain.setTargetAtTime(0, v.gain.context.currentTime, 0.2); const st = v.gain.context.currentTime + 1; v.osc.stop(st); v.osc2.stop(st); v.lfo.stop(st); } catch (e) { /* already stopped */ }
    }
    voices = null;
  }

  function speedLabel(x) {
    const perSec = x; // sky seconds per real second
    if (perSec >= 86400) return `${(perSec / 86400).toFixed(perSec >= 864000 ? 0 : 1)} days per second`;
    if (perSec >= 3600) return `${Math.round(perSec / 3600)} hours per second`;
    if (perSec >= 60) return `${Math.round(perSec / 60)} minutes per second`;
    return `${perSec}× speed`;
  }

  // Draws the moon with the right lit fraction; the lit limb faces the Sun's side.
  function drawMoon(ctx, x, y, r, ph) {
    if (!ph) return;
    CC.glow(ctx, x, y, r * 2.2, '#c9d2ff', 0.25 * ph.illumination + 0.05);
    ctx.save();
    ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fillStyle = '#15182e'; ctx.fill();
    ctx.clip();
    const k = Math.cos(ph.elongation * Math.PI / 180); // 1 new .. -1 full
    ctx.fillStyle = '#eef0ff';
    ctx.beginPath();
    // Lit half (right when waxing in the northern sky convention)
    const s = ph.waxing ? 1 : -1;
    ctx.ellipse(x, y, r, r, 0, -Math.PI / 2, Math.PI / 2, s < 0);
    ctx.ellipse(x, y, Math.abs(k) * r, r, 0, Math.PI / 2, -Math.PI / 2, (k > 0) === (s > 0));
    ctx.fill();
    ctx.restore();
  }
  window.CCSky = { drawMoon, signNoteMidi };
})();
