/* global CC, Signal */
// #8 Constellation crowd: every phone is a star at its spot in the room. People who tap at the
// same moment get joined by lines of light into a constellation with a name.
(function () {
  let bg = [], seen = new Map(), flashes = new Map(), named = new Set(), drawn = new Map();

  CCModes.constellations = {
    caption: () => ['Make a constellation', 'Tap at the same moment as the people around you, and your stars join up.'],
    init() {
      bg = [];
      for (let i = 0; i < 700; i++) bg.push({ x: Math.random(), y: Math.random(), r: Math.random(), tw: Math.random() * 7 });
      seen = new Map(); flashes = new Map(); named = new Set(); drawn = new Map();
    },
    frame(ctx, W, H, s, dt, env) {
      ctx.globalCompositeOperation = 'source-over';
      const g = ctx.createLinearGradient(0, 0, 0, H);
      g.addColorStop(0, '#020414'); g.addColorStop(1, '#0a0620');
      ctx.fillStyle = g; ctx.fillRect(0, 0, W, H);
      const t = performance.now() / 1000;
      for (const b of bg) {
        const a = 0.15 + 0.3 * Math.pow(Math.sin(t * 0.6 + b.tw), 2);
        ctx.fillStyle = `rgba(200,210,255,${a * b.r})`;
        const z = (0.6 + b.r) * W / 1600;
        ctx.fillRect(b.x * W, b.y * H, z, z);
      }
      // Margin so stars at the edge of the room aren't clipped.
      const mx = W * 0.06, my = H * 0.08;
      const X = (x) => mx + x * (W - 2 * mx), Y = (y) => my + y * (H - 2 * my);
      for (const r of CC.newRipples(s, seen)) flashes.set(r.x + ':' + r.y, 1);
      const byId = new Map(s.stars.map((st) => [st.id, st]));

      // Constellation lines grow from nothing over half a second, fade near the end of their life.
      ctx.globalCompositeOperation = 'lighter';
      const labels = [];
      for (const k of s.constellations) {
        const life = k.age / 25000;
        const grow = Math.min(1, k.age / 600);
        const alpha = Math.min(1, (1 - life) * 3) * 0.8;
        const hue = hashHue(k.name);
        ctx.lineWidth = 2 * W / 1600;
        ctx.strokeStyle = `hsla(${hue},90%,75%,${alpha})`;
        let sx = 0, sy = 0, cnt = 0;
        for (const [i, j] of k.edges) {
          const a = byId.get(k.ids[i]), b = byId.get(k.ids[j]);
          if (!a || !b) continue;
          const x1 = X(a.x), y1 = Y(a.y), x2 = X(b.x), y2 = Y(b.y);
          ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x1 + (x2 - x1) * grow, y1 + (y2 - y1) * grow); ctx.stroke();
        }
        for (const id of k.ids) { const a = byId.get(id); if (a) { sx += X(a.x); sy += Y(a.y); cnt++; } }
        if (cnt) {
          // Label above the constellation's highest star, nudged down if it would collide.
          let top = Infinity;
          for (const id of k.ids) { const a = byId.get(id); if (a) top = Math.min(top, Y(a.y)); }
          const lw = k.name.length * H * 0.014, lh = H * 0.034;
          let lx = sx / cnt, ly = top - H * 0.04;
          for (let tries = 0; tries < 8 && labels.some((L) => Math.abs(L.x - lx) < (L.w + lw) / 2 && Math.abs(L.y - ly) < lh); tries++) ly += lh;
          labels.push({ x: lx, y: ly, w: lw });
          ctx.globalCompositeOperation = 'source-over';
          CC.text(ctx, k.name, lx, ly, H * 0.026, `hsla(${hue},80%,85%,${alpha})`, 'center', 600);
          ctx.globalCompositeOperation = 'lighter';
        }
        if (!named.has(k.name) && env.audio) {
          named.add(k.name);
          const notes = [62, 65, 69, 72, 74, 77];
          k.ids.forEach((_, i) => setTimeout(() => CC.chime(env.audio, Signal.midiToHz(notes[i % notes.length] + 12), 0.07, (sx / cnt / W) * 2 - 1), i * 90));
        }
      }
      // Stars
      for (const st of s.stars) {
        const key = st.x + ':' + st.y;
        let f = flashes.get(key) || 0;
        if (f > 0) { f = Math.max(0, f - dt * 1.5); flashes.set(key, f); }
        const sizePrev = drawn.get(st.id) || 0;
        const size = CC.approach(sizePrev, (3 + st.a * 6 + f * 10) * W / 1600, 6, dt);
        drawn.set(st.id, size);
        CC.glow(ctx, X(st.x), Y(st.y), size * 4, '#bcd0ff', 0.35 + f * 0.6);
        CC.glow(ctx, X(st.x), Y(st.y), size, '#ffffff', 0.95);
      }
      if (drawn.size > s.stars.length + 200) drawn = new Map(s.stars.map((st) => [st.id, drawn.get(st.id) || 0]));
      ctx.globalCompositeOperation = 'source-over';
      CC.text(ctx, 'stage', W / 2, my * 0.45, H * 0.02, 'rgba(255,255,255,0.3)', 'center', 500);
    },
  };

  function hashHue(str) {
    let h = 0;
    for (let i = 0; i < str.length; i++) h = (h * 31 + str.charCodeAt(i)) >>> 0;
    return 180 + (h % 140);
  }
})();
