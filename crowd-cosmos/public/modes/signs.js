/* global CC, Astro, Signal */
// #11 Birth-chart moment: the screen walks through the signs present in the room. When yours comes
// up, your phone lights up (the server tells each phone), so pockets of the crowd glow at once.
(function () {
  let shown = null, pop = 0, spin = 0;
  CCModes.signs = {
    caption: () => ['Star signs', 'When your sign comes up, your phone lights up. Hold it high.'],
    init() { shown = null; pop = 0; },
    frame(ctx, W, H, s, dt, env) {
      const cx = W / 2, cy = H * 0.47, R = Math.min(W, H) * 0.36;
      const cs = s.currentSign;
      if (cs != null && cs !== shown) {
        shown = cs; pop = 1;
        if (env.audio) [0, 4, 7].forEach((iv, i) => setTimeout(() => CC.chime(env.audio, Signal.midiToHz(62 + cs + iv), 0.08), i * 110));
      }
      pop = Math.max(0, pop - dt * 0.6);
      spin += dt * 0.05;
      const col = shown != null ? CC.ELEMENT_COLORS[CC.signElement(shown)] : '#8be9ff';
      ctx.globalCompositeOperation = 'source-over';
      const g = ctx.createRadialGradient(cx, cy, 0, cx, cy, Math.max(W, H) * 0.7);
      g.addColorStop(0, CC.withAlpha(col, 0.28 + pop * 0.3)); g.addColorStop(0.5, '#07071a'); g.addColorStop(1, '#000');
      ctx.fillStyle = g; ctx.fillRect(0, 0, W, H);
      const max = Math.max(1, ...s.signs);
      for (let i = 0; i < 12; i++) {
        const a = -Math.PI / 2 + (i / 12) * Math.PI * 2 + spin;
        const c = CC.ELEMENT_COLORS[CC.signElement(i)];
        const n = s.signs[i] || 0;
        const len = R * 0.12 + R * 0.3 * (n / max);
        const active = i === shown;
        ctx.strokeStyle = CC.withAlpha(c, active ? 0.95 : 0.35);
        ctx.lineWidth = (active ? 10 : 5) * W / 1600;
        ctx.beginPath();
        ctx.moveTo(cx + Math.cos(a) * R * 0.62, cy + Math.sin(a) * R * 0.62);
        ctx.lineTo(cx + Math.cos(a) * (R * 0.62 + len), cy + Math.sin(a) * (R * 0.62 + len));
        ctx.stroke();
        const lx = cx + Math.cos(a) * R * 0.52, ly = cy + Math.sin(a) * R * 0.52;
        CC.text(ctx, Astro.SIGN_GLYPHS[i] + '︎', lx, ly, R * (active ? 0.09 : 0.06), CC.withAlpha(c, active ? 1 : 0.6));
        if (n) CC.text(ctx, String(n), cx + Math.cos(a) * (R * 0.66 + len + R * 0.05), cy + Math.sin(a) * (R * 0.66 + len + R * 0.05), R * 0.04, 'rgba(255,255,255,0.7)', 'center', 500);
      }
      if (shown != null) {
        const n = s.signs[shown] || 0;
        ctx.globalCompositeOperation = 'lighter';
        CC.glow(ctx, cx, cy, R * (0.35 + pop * 0.2), col, 0.35 + pop * 0.4);
        ctx.globalCompositeOperation = 'source-over';
        CC.text(ctx, Astro.SIGN_GLYPHS[shown] + '︎', cx, cy - R * 0.08, R * (0.28 + pop * 0.06), '#fff', 'center', 400);
        CC.text(ctx, Astro.SIGNS[shown], cx, cy + R * 0.2, R * 0.08, '#fff', 'center', 700);
        CC.text(ctx, n ? `${n} here tonight` : '', cx, cy + R * 0.3, R * 0.045, 'rgba(255,255,255,0.75)', 'center', 500);
      } else {
        CC.text(ctx, 'Add your birthday on your phone', cx, cy, R * 0.06, 'rgba(255,255,255,0.8)', 'center', 600);
      }
    },
  };
})();
