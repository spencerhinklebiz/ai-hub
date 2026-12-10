/* global CC, LightFX */
// Phone lights, as seen from above: every dot is a phone in the room, lit exactly as that phone is.
(function () {
  const hashes = new Map();
  function h(id) { let v = hashes.get(id); if (v == null) { v = LightFX.hashString(String(id)); hashes.set(id, v); } return v; }
  let gridCache = null, gridKey = '';

  CC.roomRect = (W, H) => {
    const w = Math.min(W * 0.86, H * 1.45), hh = w / 1.6;
    return { x: (W - w) / 2, y: H * 0.1, w, h: Math.min(hh, H * 0.76) };
  };

  CCModes.lights = {
    caption: () => ['Phone lights', 'Every dot is a phone in the room, lit by the show. Hold yours up.'],
    init() {},
    frame(ctx, W, H, s, dt, env) {
      ctx.globalCompositeOperation = 'source-over';
      ctx.fillStyle = 'rgba(0,0,0,0.35)';
      ctx.fillRect(0, 0, W, H);
      const R = CC.roomRect(W, H);
      // Stage edge and room outline.
      ctx.fillStyle = 'rgba(120,130,220,0.35)';
      ctx.fillRect(R.x + R.w * 0.25, R.y - H * 0.03, R.w * 0.5, H * 0.008);
      ctx.font = `${Math.round(H * 0.018)}px system-ui`;
      ctx.textAlign = 'center';
      ctx.fillStyle = 'rgba(160,170,230,0.5)';
      ctx.fillText('stage', R.x + R.w / 2, R.y - H * 0.04);
      ctx.strokeStyle = 'rgba(90,100,180,0.18)';
      ctx.lineWidth = 1;
      ctx.strokeRect(R.x, R.y, R.w, R.h);

      const live = env.live || {};
      const cue = live.cue || { fx: 'black', t0: 0 };
      const t = env.serverNow ? env.serverNow() : Date.now();
      let px = null;
      if (cue.fx === 'pixel' && s.grid) {
        if (s.grid.px !== gridKey) { gridKey = s.grid.px; const b = atob(s.grid.px); gridCache = { cols: s.grid.cols, rows: s.grid.rows, b }; }
        px = gridCache;
      }
      const n = s.stars.length;
      // Each phone: a small screen-shaped light with a soft halo, sized so a full room doesn't blur into one blob.
      const r = Math.max(1.5, Math.min(H * 0.012, Math.sqrt((R.w * R.h) / Math.max(1, n)) * 0.22));
      for (const st of s.stars) {
        const node = { x: st.x, y: st.y, h: h(st.id), vote: st.v != null ? st.v : null };
        if (px) {
          const i = (Math.min(px.rows - 1, Math.floor(st.y * px.rows)) * px.cols + Math.min(px.cols - 1, Math.floor(st.x * px.cols))) * 3;
          node.px = [px.b.charCodeAt(i), px.b.charCodeAt(i + 1), px.b.charCodeAt(i + 2)];
        }
        const c = LightFX.blendedColor(live.prev, cue, node, t);
        const lum = (c[0] + c[1] + c[2]) / 765;
        const x = R.x + st.x * R.w, y = R.y + st.y * R.h;
        if (lum < 0.02) { ctx.fillStyle = 'rgba(70,80,130,0.35)'; ctx.fillRect(x - 1, y - 1, 2, 2); continue; }
        const col = `rgb(${c[0] | 0},${c[1] | 0},${c[2] | 0})`;
        ctx.globalCompositeOperation = 'lighter'; // light adds up, so dark phones add nothing
        const halo = ctx.createRadialGradient(x, y, 0, x, y, r * 2.2);
        halo.addColorStop(0, `rgba(${c[0] | 0},${c[1] | 0},${c[2] | 0},${0.1 + 0.15 * lum})`);
        halo.addColorStop(1, 'rgba(0,0,0,0)');
        ctx.fillStyle = halo;
        ctx.fillRect(x - r * 2.2, y - r * 2.2, r * 4.4, r * 4.4);
        ctx.fillStyle = col;
        ctx.fillRect(x - r * 0.45, y - r * 0.75, r * 0.9, r * 1.5);
        ctx.globalCompositeOperation = 'source-over';
      }
      if (cue.label) {
        ctx.font = `600 ${Math.round(H * 0.024)}px system-ui`;
        ctx.textAlign = 'right';
        ctx.fillStyle = 'rgba(230,235,255,0.75)';
        ctx.fillText(cue.label, R.x + R.w, R.y - H * 0.04);
      }
    },
  };
})();
