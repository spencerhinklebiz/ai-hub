/* global CC */
// #7 Heartbeat room: the room's median pulse is the metronome. Every shared heart is a small light
// beating at its own rate; the big field breathes at the crowd's rate with a lub-dub envelope.
(function () {
  let beatPhase = 0, bpm = 72, field = [], heartPhases = new Map(), lastBeatIdx = -1;

  // lub-dub: a strong beat then a softer one 0.32 of the way through the cycle.
  function lubdub(ph) {
    const a = Math.exp(-Math.pow((ph - 0.02) * 14, 2));
    const b = 0.6 * Math.exp(-Math.pow((ph - 0.3) * 16, 2));
    return a + b;
  }

  CCModes.heart = {
    caption: () => ['Heartbeat room', "The room beats at everyone's average pulse. Share yours: cover your phone's back camera with a fingertip."],
    init(W, H) {
      field = [];
      const n = 900;
      for (let i = 0; i < n; i++) {
        const a = Math.random() * Math.PI * 2, r = Math.sqrt(Math.random());
        field.push({ a, r, w: 0.5 + Math.random(), h: Math.random() * 40 - 20 });
      }
      heartPhases = new Map();
    },
    frame(ctx, W, H, s, dt, env) {
      const target = s.bpm > 0 ? s.bpm : 72;
      bpm = CC.approach(bpm, target, 0.8, dt);
      beatPhase = (beatPhase + dt * bpm / 60) % 1;
      const beat = lubdub(beatPhase);
      const cx = W / 2, cy = H / 2, R = Math.min(W, H) * 0.46;
      // Faster crowd pulse pushes colour from deep violet toward hot red.
      const heat = Math.max(0, Math.min(1, (bpm - 60) / 70));
      const hue = 285 + heat * 75; // 285 violet -> 360 red
      CC.fadeCanvas(ctx, W, H, 0.22, '#050007');
      ctx.globalCompositeOperation = 'lighter';
      CC.glow(ctx, cx, cy, R * (0.55 + beat * 0.25), `hsl(${hue % 360},90%,55%)`, 0.25 + beat * 0.45);
      const t = performance.now() / 1000;
      for (const p of field) {
        const rr = p.r * R * (0.9 + 0.12 * beat * (1 - p.r)) ;
        const a = p.a + t * 0.03 * p.w;
        const x = cx + Math.cos(a) * rr, y = cy + Math.sin(a) * rr * 0.92;
        const size = (1 + beat * 2.5 * (1 - p.r)) * W / 1500;
        ctx.fillStyle = `hsla(${(hue + p.h) % 360},90%,${55 + beat * 25}%,${0.25 + beat * 0.5 * (1 - p.r)})`;
        ctx.fillRect(x, y, size * 1.6, size * 1.6);
      }
      // Each shared heart, at its spot in the room, beating at its own rate.
      for (const h of s.hearts) {
        const ph = ((heartPhases.get(h.id) || Math.random()) + dt * h.bpm / 60) % 1;
        heartPhases.set(h.id, ph);
        const b = lubdub(ph);
        CC.glow(ctx, h.x * W, h.y * H, (8 + b * 22) * W / 1500, `hsl(${(330 + (h.bpm - 70)) % 360},95%,62%)`, 0.35 + b * 0.6);
      }
      if (heartPhases.size > s.hearts.length * 2 + 50) heartPhases = new Map([...heartPhases].slice(-s.hearts.length));
      ctx.globalCompositeOperation = 'source-over';
      CC.text(ctx, s.bpm > 0 ? `${Math.round(bpm)}` : '—', cx, cy - R * 0.04, R * (0.26 + beat * 0.02), `rgba(255,240,250,${0.85})`, 'center', 750);
      CC.text(ctx, s.hearts.length ? `beats per minute · ${s.hearts.length} ${s.hearts.length === 1 ? 'heart' : 'hearts'}` : 'waiting for the first heartbeat', cx, cy + R * 0.2, R * 0.05, 'rgba(255,230,245,0.65)', 'center', 500);

      // Thump on each beat (phase wrapped around since the last frame).
      if (env.audio && beatPhase < lastBeatIdx) thump(env.audio, 0.5 + heat * 0.3);
      lastBeatIdx = beatPhase;
    },
  };

  function thump(audio, level) {
    const { ctx, bus } = audio;
    const t = ctx.currentTime;
    [0, 0.3 * 60 / bpm].forEach((off, i) => {
      const o = ctx.createOscillator();
      o.type = 'sine';
      o.frequency.setValueAtTime(70, t + off);
      o.frequency.exponentialRampToValueAtTime(38, t + off + 0.18);
      const g = ctx.createGain();
      g.gain.setValueAtTime(0, t + off);
      g.gain.linearRampToValueAtTime(level * (i ? 0.55 : 1) * 0.5, t + off + 0.008);
      g.gain.exponentialRampToValueAtTime(0.0001, t + off + 0.3);
      o.connect(g).connect(bus);
      o.start(t + off);
      o.stop(t + off + 0.35);
    });
  }
})();
