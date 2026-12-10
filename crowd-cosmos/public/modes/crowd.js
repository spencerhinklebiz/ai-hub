/* global CC, Noise */
// #1 Crowd-reactive visuals: everyone's tilt steers a flow field; shaking speeds it up; taps send ripples.
(function () {
  let parts = [], energy = 0, tx = 0, ty = 0, hue = 200, seenRipples = new Map();
  const rings = [];

  CCModes.crowd = {
    caption: () => ['Move the room', 'Tilt your phone to steer. Shake it to speed everything up. Tap to send a ripple.'],
    init(W, H) {
      const n = Math.min(4000, Math.floor((W * H) / 450));
      parts = [];
      for (let i = 0; i < n; i++) parts.push(spawn(W, H));
      rings.length = 0;
      seenRipples = new Map();
    },
    resize(W, H) { this.init(W, H); },
    frame(ctx, W, H, s, dt) {
      energy = CC.approach(energy, s.energy, 3, dt);
      tx = CC.approach(tx, s.tilt.x, 2, dt);
      ty = CC.approach(ty, s.tilt.y, 2, dt);
      // Tilt left = deep blue, right = magenta/amber. Energy pushes saturation and brightness.
      const targetHue = 215 + tx * 95;
      hue = CC.approach(hue, targetHue, 1.5, dt);
      CC.fadeCanvas(ctx, W, H, 0.06 + 0.06 * (1 - energy));
      ctx.globalCompositeOperation = 'lighter';
      const t = performance.now() / 1000;
      const speed = (0.6 + energy * 3.2) * Math.min(W, H) / 900;
      const scale = 0.0016 * (1500 / Math.max(W, H));
      const biasA = Math.atan2(ty, tx);
      const biasM = Math.min(1, Math.hypot(tx, ty));
      ctx.lineWidth = 1.2 * (W / 1500) + energy * 1.2;
      for (const p of parts) {
        const n = Noise.noise3(p.x * scale, p.y * scale, t * (0.08 + energy * 0.25));
        let a = n * Math.PI * 2.2;
        // Blend the noise direction with the crowd's average tilt direction.
        const bx = Math.cos(a) * (1 - biasM * 0.7) + Math.cos(biasA) * biasM * 0.7;
        const by = Math.sin(a) * (1 - biasM * 0.7) + Math.sin(biasA) * biasM * 0.7;
        const nx = p.x + bx * speed * p.s, ny = p.y + by * speed * p.s;
        const h = (hue + p.h + n * 40) % 360;
        ctx.strokeStyle = `hsla(${h},${70 + energy * 25}%,${45 + energy * 20}%,${0.18 + energy * 0.3})`;
        ctx.beginPath(); ctx.moveTo(p.x, p.y); ctx.lineTo(nx, ny); ctx.stroke();
        p.x = nx; p.y = ny; p.life -= dt;
        if (p.life <= 0 || p.x < 0 || p.y < 0 || p.x > W || p.y > H) Object.assign(p, spawn(W, H));
      }
      // Ripples from taps.
      CC.newRipples(s, seenRipples).forEach((r) => rings.push({ x: r.x * W, y: r.y * H, r: 0, a: 1, h: hue }));
      ctx.lineWidth = 2 * (W / 1500);
      for (let i = rings.length - 1; i >= 0; i--) {
        const g = rings[i];
        g.r += dt * Math.min(W, H) * 0.3; g.a -= dt * 1.1;
        if (g.a <= 0) { rings.splice(i, 1); continue; }
        ctx.strokeStyle = `hsla(${(g.h + 40) % 360},90%,70%,${g.a * 0.35})`;
        ctx.beginPath(); ctx.arc(g.x, g.y, g.r, 0, Math.PI * 2); ctx.stroke();
      }
      ctx.globalCompositeOperation = 'source-over';
      // Energy meter: a thin arc at the top.
      const barW = W * 0.3 * energy;
      ctx.fillStyle = `hsla(${hue},90%,65%,0.7)`;
      ctx.fillRect(W / 2 - barW / 2, H * 0.03, barW, Math.max(2, H * 0.004));
    },
  };

  function spawn(W, H) {
    return { x: Math.random() * W, y: Math.random() * H, s: 0.5 + Math.random(), h: Math.random() * 60 - 30, life: 2 + Math.random() * 6 };
  }
})();
