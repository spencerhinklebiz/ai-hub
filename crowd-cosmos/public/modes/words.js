/* global CC */
// Words from the crowd: everything people send becomes a slowly breathing cloud. Words sent more often grow.
(function () {
  let words = new Map(), flyers = [], lastKey = '';

  function layout(W, H, counts, colors) {
    const max = counts.length ? counts[0][1] : 1;
    const placed = [];
    const ctx = document.createElement('canvas').getContext('2d');
    counts.forEach(([w, c], i) => {
      const size = Math.round(H * (0.03 + 0.07 * Math.sqrt(c / max)));
      ctx.font = `700 ${size}px system-ui`;
      const tw = ctx.measureText(w).width, th = size * 1.05;
      // Spiral out from the centre until the word fits.
      let x = W / 2, y = H * 0.47, a = i * 0.9, rad = 0;
      for (let k = 0; k < 900; k++) {
        const box = { x: x - tw / 2 - 8, y: y - th / 2 - 4, w: tw + 16, h: th + 8 };
        if (!placed.some((p) => box.x < p.x + p.w && box.x + box.w > p.x && box.y < p.y + p.h && box.y + box.h > p.y) && box.y > H * 0.08 && box.y + box.h < H * 0.7) { placed.push(box); break; }
        a += 0.35; rad += H * 0.0035;
        x = W / 2 + Math.cos(a) * rad * 1.6; y = H * 0.47 + Math.sin(a) * rad;
      }
      let o = words.get(w);
      if (!o) { o = { w, x: W / 2, y: H * 0.47, size: 1, color: colors.get(w) || '#cfd8ff', born: performance.now() }; words.set(w, o); }
      Object.assign(o, { tx: x, ty: y, tsize: size, color: colors.get(w) || o.color, alive: true });
    });
    for (const [k, o] of words) { if (!o.alive) words.delete(k); else o.alive = false; }
  }

  CCModes.words = {
    caption: () => ['Words from the crowd', 'Send a word from your phone, or text the show. Every word joins the cloud.'],
    init() { words = new Map(); flyers = []; lastKey = ''; },
    resize() { lastKey = ''; },
    frame(ctx, W, H, s, dt, env) {
      const live = env.live || {};
      ctx.globalCompositeOperation = 'source-over';
      ctx.fillStyle = '#04050d';
      ctx.fillRect(0, 0, W, H);
      const counts = live.words || [];
      const key = counts.map((c) => c.join(':')).join('|') + W + 'x' + H;
      if (key !== lastKey) { lastKey = key; layout(W, H, counts, live.wordColors || new Map()); }
      for (const m of live.newTexts || []) flyers.push({ text: m.text, color: m.color, t: 0 });
      if (live.newTexts) live.newTexts.length = 0;
      const now = performance.now() / 1000;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      for (const o of words.values()) {
        o.x = CC.approach(o.x, o.tx, 2.5, dt); o.y = CC.approach(o.y, o.ty, 2.5, dt); o.size = CC.approach(o.size, o.tsize, 3, dt);
        const breathe = 1 + 0.03 * Math.sin(now * 1.3 + o.tx * 0.01);
        ctx.font = `700 ${Math.max(1, o.size * breathe)}px system-ui`;
        ctx.shadowColor = o.color; ctx.shadowBlur = o.size * 0.5;
        ctx.fillStyle = o.color;
        ctx.fillText(o.w, o.x, o.y);
      }
      ctx.shadowBlur = 0;
      // The newest message flies in big across the middle, then dissolves into the cloud.
      flyers = flyers.filter((f) => f.t < 3);
      const f = flyers[0];
      if (f) {
        f.t += dt;
        const k = f.t < 0.5 ? f.t / 0.5 : f.t > 2.4 ? 1 - (f.t - 2.4) / 0.6 : 1;
        const size = Math.min(H * 0.11, (W * 0.85) / Math.max(4, f.text.length * 0.55));
        ctx.globalAlpha = Math.max(0, k);
        ctx.fillStyle = 'rgba(4,5,13,0.92)';
        ctx.fillRect(0, H * 0.47 - size, W, size * 2);
        ctx.font = `800 ${size}px system-ui`;
        ctx.shadowColor = f.color; ctx.shadowBlur = size * 0.6;
        ctx.fillStyle = '#fff';
        ctx.fillText(f.text, W / 2 + (1 - Math.min(1, f.t / 0.6)) * W * 0.2, H * 0.47);
        ctx.shadowBlur = 0; ctx.globalAlpha = 1;
      }
      if (!counts.length && !f) {
        ctx.font = `600 ${Math.round(H * 0.04)}px system-ui`;
        ctx.fillStyle = 'rgba(200,210,255,0.6)';
        ctx.fillText('Send a word from your phone', W / 2, H * 0.47);
      }
      ctx.textBaseline = 'alphabetic';
    },
  };
})();
