/* global CC, Signal */
// #10 Collective chant synth: every hum is snapped to the scale and becomes one voice of a choir.
// Visual: each voice is a glowing ribbon whose height is its pitch; the room's chord sits in the middle.
(function () {
  const HUES = [0, 30, 55, 90, 140, 175, 195, 215, 245, 275, 300, 330]; // per pitch class
  let ribbons = new Map(), choir = new Map(), chordShown = '', chordAlpha = 0;
  const MAX_VOICES = 24;

  CCModes.chant = {
    caption: () => ['Hum together', 'Hum any note. Every voice is tuned into one chord.'],
    init() { ribbons = new Map(); chordShown = ''; chordAlpha = 0; },
    stop() { for (const v of choir.values()) release(v); choir = new Map(); },
    frame(ctx, W, H, s, dt) {
      CC.fadeCanvas(ctx, W, H, 0.18, '#03020a');
      ctx.globalCompositeOperation = 'lighter';
      const t = performance.now() / 1000;
      const lo = Signal.hzToMidi(70), hi = Signal.hzToMidi(700);
      const live = new Set();
      for (const v of s.voices) {
        live.add(v.id);
        const r = ribbons.get(v.id) || { y: null, a: 0, ph: Math.random() * 10 };
        const yT = H * (0.9 - 0.8 * (Signal.hzToMidi(v.hz) - lo) / (hi - lo));
        r.y = r.y == null ? yT : CC.approach(r.y, yT, 5, dt);
        r.a = CC.approach(r.a, v.level, 4, dt);
        r.pc = Math.round(Signal.hzToMidi(v.hz)) % 12;
        r.x = v.x;
        ribbons.set(v.id, r);
      }
      const crowdDim = 1 / Math.sqrt(Math.max(1, ribbons.size / 6));
      for (const [id, r] of ribbons) {
        if (!live.has(id)) { r.a = CC.approach(r.a, 0, 3, dt); if (r.a < 0.01) { ribbons.delete(id); continue; } }
        const hue = HUES[r.pc || 0];
        ctx.strokeStyle = `hsla(${hue},90%,62%,${(0.2 + r.a * 0.45) * crowdDim})`;
        ctx.lineWidth = (1.5 + r.a * 4 * crowdDim) * W / 1600;
        ctx.beginPath();
        const amp = H * 0.012 * (0.5 + r.a);
        for (let x = 0; x <= W; x += W / 120) {
          const u = x / W;
          const y = r.y + Math.sin(u * 18 + t * 2.4 + r.ph) * amp * Math.exp(-Math.pow((u - r.x) * 2.5, 2)) * 3 + Math.sin(u * 5 + t + r.ph) * amp * 0.5;
          if (x === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
        }
        ctx.stroke();
      }
      ctx.globalCompositeOperation = 'source-over';
      const name = s.chord && s.chord.name;
      if (name && name !== chordShown) { chordShown = name; chordAlpha = 0.2; }
      chordAlpha = CC.approach(chordAlpha, name ? 1 : 0, 2, dt);
      if (chordShown) {
        const bw = Math.max(H * 0.42, chordShown.length * H * 0.11);
        const g = ctx.createRadialGradient(W / 2, H * 0.5, 0, W / 2, H * 0.5, bw * 0.75);
        g.addColorStop(0, `rgba(3,2,10,${0.85 * chordAlpha})`); g.addColorStop(1, 'rgba(3,2,10,0)');
        ctx.fillStyle = g; ctx.fillRect(W / 2 - bw, H * 0.2, bw * 2, H * 0.6);
      }
      CC.text(ctx, chordShown || '', W / 2, H * 0.47, H * 0.18, `rgba(255,255,255,${0.92 * chordAlpha})`, 'center', 750);
      CC.text(ctx, s.voices.length ? `${s.voices.length} ${s.voices.length === 1 ? 'voice' : 'voices'}` : 'hum into your phone', W / 2, H * 0.6, H * 0.03, `rgba(255,255,255,0.6)`, 'center', 500);
    },
    audioFrame(s, dt, env) {
      const a = env.audio;
      const voices = s.voices.slice().sort((x, y) => y.level - x.level).slice(0, MAX_VOICES);
      const live = new Set();
      const norm = 0.22 / Math.sqrt(Math.max(1, voices.length));
      for (const v of voices) {
        live.add(v.id);
        let c = choir.get(v.id);
        if (!c) { c = makeVoice(a, v.x); choir.set(v.id, c); }
        const tNow = a.ctx.currentTime;
        c.o1.frequency.setTargetAtTime(v.hz, tNow, 0.08);
        c.o2.frequency.setTargetAtTime(v.hz * 1.006, tNow, 0.08);
        c.o3.frequency.setTargetAtTime(v.hz * 0.5, tNow, 0.08);
        c.g.gain.setTargetAtTime(norm * (0.4 + v.level * 0.6), tNow, 0.15);
      }
      for (const [id, c] of choir) if (!live.has(id)) { release(c); choir.delete(id); }
    },
  };

  // A soft "aah": two detuned saws and a sub sine through a formant-ish band-pass.
  function makeVoice(audio, x) {
    const { ctx, bus } = audio;
    const o1 = ctx.createOscillator(); o1.type = 'sawtooth';
    const o2 = ctx.createOscillator(); o2.type = 'sawtooth';
    const o3 = ctx.createOscillator(); o3.type = 'sine';
    const f1 = ctx.createBiquadFilter(); f1.type = 'bandpass'; f1.frequency.value = 800; f1.Q.value = 2.5;
    const f2 = ctx.createBiquadFilter(); f2.type = 'bandpass'; f2.frequency.value = 1150; f2.Q.value = 3;
    const lp = ctx.createBiquadFilter(); lp.type = 'lowpass'; lp.frequency.value = 2400;
    const g = ctx.createGain(); g.gain.value = 0;
    o1.connect(f1); o2.connect(f1); o1.connect(f2); o2.connect(f2);
    f1.connect(lp); f2.connect(lp); o3.connect(lp);
    lp.connect(g);
    let out = g;
    if (ctx.createStereoPanner) { const p = ctx.createStereoPanner(); p.pan.value = (x || 0.5) * 1.6 - 0.8; g.connect(p); out = p; }
    out.connect(bus);
    o1.start(); o2.start(); o3.start();
    return { o1, o2, o3, g, ctx };
  }
  function release(c) {
    const t = c.ctx.currentTime;
    c.g.gain.setTargetAtTime(0, t, 0.25);
    [c.o1, c.o2, c.o3].forEach((o) => { try { o.stop(t + 1.5); } catch (e) { /* ok */ } });
  }
})();
