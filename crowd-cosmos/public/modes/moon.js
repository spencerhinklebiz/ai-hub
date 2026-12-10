/* global CC, Astro, CCSky, Noise */
// #9 Moon-phase show clock: the real sky over the venue sets the mood.
// Planetary hour ruler -> palette. Moon phase -> how much light. Sun altitude -> dusk/night/day.
// Planets above the horizon are drawn where they really are (azimuth across, altitude up).
// Crowd energy stirs the "wind" and brightens the moon.
(function () {
  const PALETTES = {
    Saturn: ['#0b0f24', '#2b2f52', '#c9b27a'],
    Jupiter: ['#120a2e', '#3c1f7a', '#b48cff'],
    Mars: ['#1d0406', '#6e1214', '#ff5a4a'],
    Sun: ['#1a0f02', '#7a4a0c', '#ffd36b'],
    Venus: ['#0b1a14', '#1f5e4a', '#ff9ccf'],
    Mercury: ['#03161a', '#0f5560', '#7ff0d0'],
    Moon: ['#0a0c1c', '#2c3366', '#e8ecff'],
  };
  const MOODS = {
    Saturn: 'slow and heavy', Jupiter: 'big and generous', Mars: 'hot and driving', Sun: 'bright and proud',
    Venus: 'warm and lush', Mercury: 'quick and playful', Moon: 'dreamy and tidal',
  };
  let sky = null, lastCompute = 0, wind = [], energy = 0, cur = null;

  function compute(env) {
    const d = env.skyNow();
    const { lat, lon } = env.venue;
    const hour = Astro.planetaryHour(d, lat, lon);
    const phase = Astro.moonPhase(d);
    const above = [];
    for (const b of Astro.BODIES) {
      const h = Astro.horizontal(b, d, lat, lon);
      if (h.alt > -2) above.push({ b, alt: h.alt, az: h.az });
    }
    const sunAlt = Astro.horizontal('Sun', d, lat, lon).alt;
    const moonEv = Astro.riseSet('Moon', d, lat, lon);
    const nextMoon = moonEv.filter((e) => e.time > d)[0];
    sky = { d, hour, phase, above, sunAlt, nextMoon };
  }

  function mix(a, b, t) {
    const pa = parseInt(a.slice(1), 16), pb = parseInt(b.slice(1), 16);
    const ch = (s) => Math.round(((pa >> s) & 255) * (1 - t) + ((pb >> s) & 255) * t);
    return `rgb(${ch(16)},${ch(8)},${ch(0)})`;
  }

  CCModes.moon = {
    caption: (env) => ['Under this moon', `The real sky over ${env.venue.name} sets the mood. Shake your phone to stir it.`],
    init(W, H, env) {
      compute(env);
      wind = [];
      for (let i = 0; i < 1400; i++) wind.push({ x: Math.random() * W, y: Math.random() * H, s: Math.random() });
    },
    venueChanged(env) { compute(env); },
    frame(ctx, W, H, s, dt, env) {
      const now = performance.now();
      if (now - lastCompute > (env.skySpeed > 1 ? 100 : 10000)) { compute(env); lastCompute = now; }
      if (!sky) return;
      energy = CC.approach(energy, s.energy || 0, 2, dt);
      const ruler = sky.hour ? sky.hour.ruler : 'Moon';
      const pal = PALETTES[ruler];
      // Daylight lifts the sky; deep night keeps it dark.
      const day = Math.max(0, Math.min(1, (sky.sunAlt + 12) / 24));
      const top = mix(pal[0], '#3d6fb8', day * 0.8), bottom = mix(pal[1], '#f0b37a', day * 0.6);
      const g = ctx.createLinearGradient(0, 0, 0, H);
      g.addColorStop(0, top); g.addColorStop(0.78, bottom); g.addColorStop(0.78, '#020205'); g.addColorStop(1, '#000');
      ctx.globalCompositeOperation = 'source-over';
      ctx.fillStyle = g; ctx.fillRect(0, 0, W, H);
      const horizonY = H * 0.78;

      // Wind particles: speed and turbulence from the crowd.
      ctx.globalCompositeOperation = 'lighter';
      const t = now / 1000;
      ctx.fillStyle = CC.withAlpha(pal[2], 0.1 + energy * 0.25);
      for (const p of wind) {
        const n = Noise.noise3(p.x * 0.002, p.y * 0.003, t * 0.1);
        p.x += (0.4 + energy * 4) * (1 + p.s) * W / 1500 + n * energy * 3;
        p.y += n * (0.3 + energy * 2);
        if (p.x > W) { p.x = 0; p.y = Math.random() * horizonY; }
        if (p.y > horizonY || p.y < 0) p.y = Math.random() * horizonY;
        const z = (1 + p.s) * W / 1500;
        ctx.fillRect(p.x, p.y, z * (1 + energy * 6), z);
      }

      // Bodies above the horizon: azimuth 90 (east) at the left edge to 270 (west) at the right.
      // Bodies in the north wrap to the edges.
      for (const o of sky.above) {
        let az = o.az; if (az < 45) az += 360;
        const x = ((az - 45) / 360) * W;
        const y = horizonY - (o.alt / 90) * horizonY * 0.95;
        if (o.b === 'Moon') {
          const r = H * 0.09 * (1 + energy * 0.12);
          CC.glow(ctx, x, y, r * 4, '#dfe6ff', (0.12 + 0.35 * sky.phase.illumination) * (0.8 + energy * 0.5));
          ctx.globalCompositeOperation = 'source-over';
          CCSky.drawMoon(ctx, x, y, r, sky.phase);
          ctx.globalCompositeOperation = 'lighter';
        } else if (o.b === 'Sun') {
          CC.glow(ctx, x, y, H * 0.3, '#ffcf7a', 0.6);
        } else {
          CC.glow(ctx, x, y, H * 0.02, CC.PLANET_COLORS[o.b], 0.9);
          ctx.globalCompositeOperation = 'source-over';
          CC.text(ctx, Astro.GLYPHS[o.b] + '︎', x, y - H * 0.035, H * 0.028, CC.withAlpha(CC.PLANET_COLORS[o.b], 0.9));
          ctx.globalCompositeOperation = 'lighter';
        }
      }
      // If the moon is down, show it small, below the horizon line, so the phase still reads.
      if (!sky.above.some((o) => o.b === 'Moon')) {
        ctx.globalCompositeOperation = 'source-over';
        CCSky.drawMoon(ctx, W * 0.94, H * 0.17, H * 0.04, sky.phase);
        CC.text(ctx, "moon below the horizon", W * 0.94, H * 0.23, H * 0.016, "rgba(255,255,255,0.5)", "center", 500);
      }
      ctx.globalCompositeOperation = 'source-over';
      // Horizon line + compass
      ctx.fillStyle = CC.withAlpha(pal[2], 0.5);
      ctx.fillRect(0, horizonY, W, Math.max(1, H * 0.002));
      ['E', 'SE', 'S', 'SW', 'W', 'NW', 'N', 'NE'].forEach((lbl, i) => CC.text(ctx, lbl, ((i * 45 + 45) / 360) * W, horizonY + H * 0.03, H * 0.018, 'rgba(255,255,255,0.35)', 'center', 500));

      // The clock face text
      const hr = sky.hour;
      const timeFmt = { hour: '2-digit', minute: '2-digit' };
      const lines = [
        hr ? `Hour of ${hr.ruler} · ${MOODS[hr.ruler]}` : 'The sun stays up or down all day here',
        `${sky.phase.name}, ${Math.round(sky.phase.illumination * 100)}% lit`,
        hr ? `${hr.ruler}'s hour ends at ${hr.end.toLocaleTimeString(undefined, timeFmt)}${sky.nextMoon ? ` · moon${sky.nextMoon.type} ${sky.nextMoon.time.toLocaleTimeString(undefined, timeFmt)}` : ''}` : '',
      ];
      ctx.save(); ctx.shadowColor = 'rgba(0,0,0,0.6)'; ctx.shadowBlur = H * 0.02;
      CC.text(ctx, lines[0], W * 0.035, H * 0.07, H * 0.04, '#fff', 'left', 650);
      CC.text(ctx, lines[1], W * 0.035, H * 0.125, H * 0.026, 'rgba(255,255,255,0.8)', 'left', 500);
      CC.text(ctx, lines[2], W * 0.035, H * 0.165, H * 0.021, 'rgba(255,255,255,0.6)', 'left', 500);
      ctx.restore();
      if (hr) {
        // Progress through the current planetary hour.
        ctx.fillStyle = CC.withAlpha(pal[2], 0.8);
        ctx.fillRect(W * 0.035, H * 0.19, W * 0.25 * hr.progress, Math.max(2, H * 0.003));
      }
      cur = sky;
    },
    debug: () => cur,
  };
})();
