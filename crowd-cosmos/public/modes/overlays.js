/* global CC */
// Moments that sit on top of any screen mode: the golden ticket, a vote, duets, text cards, mapping.
CC.overlays = (function () {
  const sparks = [];
  function room(W, H) { return CC.roomRect ? CC.roomRect(W, H) : { x: 0, y: 0, w: W, h: H }; }
  function at(R, p) { return p ? [R.x + p.x * R.w, R.y + p.y * R.h] : [R.x + R.w / 2, R.y + R.h / 2]; }

  function frame(ctx, W, H, s, dt, env) {
    const L = env.live;
    if (!L) return;
    const R = room(W, H), now = Date.now();
    ctx.save();
    ctx.globalCompositeOperation = 'source-over';
    ctx.textAlign = 'center';
    let top = H * 0.05; // banners at the top stack downward from here

    // Vote: the question and live bars.
    const v = L.vote || (L.voteEnd && now - L.voteEnd.at < 6000 ? L.voteEnd : null);
    if (v) {
      const counts = (L.vote ? L.tally : L.voteEnd.counts) || [];
      const total = counts.reduce((a, b) => a + b, 0) || 1;
      const bw = W * 0.5, bx = W / 2 - bw / 2, bh = H * 0.05;
      const by = top + H * 0.11;
      const boxH = by - top + v.options.length * bh * 1.25 + H * 0.01;
      ctx.fillStyle = 'rgba(4,5,13,0.8)';
      ctx.fillRect(bx - W * 0.02, top, bw + W * 0.04, boxH);
      ctx.font = `800 ${Math.round(H * 0.045)}px system-ui`; ctx.fillStyle = '#fff';
      ctx.fillText(L.vote ? v.question : `The room picked ${v.options[L.voteEnd.winner] ? v.options[L.voteEnd.winner].label : 'nothing'}`, W / 2, top + H * 0.055);
      if (L.vote) { ctx.font = `${Math.round(H * 0.022)}px system-ui`; ctx.fillStyle = '#c8ccf0'; ctx.fillText(`${Math.max(0, Math.ceil((v.endsAt - (env.serverNow ? env.serverNow() : now)) / 1000))} s · vote on your phone`, W / 2, top + H * 0.09); }
      v.options.forEach((o, i) => {
        const y = by + i * bh * 1.25, k = (counts[i] || 0) / total;
        ctx.fillStyle = 'rgba(255,255,255,0.08)'; ctx.fillRect(bx, y, bw, bh);
        ctx.fillStyle = o.color; ctx.fillRect(bx, y, bw * k, bh);
        ctx.textAlign = 'left'; ctx.font = `700 ${Math.round(bh * 0.5)}px system-ui`; ctx.fillStyle = '#fff';
        ctx.fillText(`${o.label}  ${Math.round(k * 100)}%`, bx + bh * 0.3, y + bh * 0.66);
        ctx.textAlign = 'center';
      });
      top += boxH + H * 0.02;
    }

    // Golden ticket: a burst over the winner's spot.
    if (L.golden && now - L.golden.at < 9000) {
      const k = (now - L.golden.at) / 1000;
      const [x, y] = at(R, L.golden.pos);
      if (sparks.length < 160 && k < 2.5) for (let i = 0; i < 6; i++) { const a = Math.random() * Math.PI * 2, v = (0.2 + Math.random()) * H * 0.25; sparks.push({ x, y, vx: Math.cos(a) * v, vy: Math.sin(a) * v - H * 0.1, life: 1 + Math.random() }); }
      ctx.globalCompositeOperation = 'lighter';
      CC.glow(ctx, x, y, H * (0.08 + 0.02 * Math.sin(k * 6)), '#ffcc33', 0.9);
      ctx.globalCompositeOperation = 'source-over';
      ctx.fillStyle = 'rgba(4,5,13,0.6)'; ctx.fillRect(W * 0.25, top, W * 0.5, H * 0.105);
      ctx.font = `800 ${Math.round(H * 0.05)}px system-ui`;
      ctx.fillStyle = '#ffd860'; ctx.shadowColor = '#ff9a00'; ctx.shadowBlur = H * 0.03;
      ctx.fillText('Golden ticket!', W / 2, top + H * 0.05);
      ctx.font = `600 ${Math.round(H * 0.026)}px system-ui`;
      ctx.shadowBlur = 0; ctx.fillStyle = '#fff3c4';
      ctx.fillText(L.golden.zone ? `Somewhere ${/^(front|back|middle|left|right|centre)/i.test(L.golden.zone) ? 'at the ' : 'in '}${L.golden.zone.toLowerCase()}. Check your phone.` : 'Somebody\'s phone just turned gold. Check yours.', W / 2, top + H * 0.088);
      top += H * 0.125;
    }
    for (let i = sparks.length - 1; i >= 0; i--) {
      const p = sparks[i];
      p.x += p.vx * dt; p.y += p.vy * dt; p.vy += H * 0.35 * dt; p.life -= dt;
      if (p.life <= 0) { sparks.splice(i, 1); continue; }
      ctx.fillStyle = `rgba(255,${200 + Math.random() * 55 | 0},80,${Math.min(1, p.life)})`;
      ctx.fillRect(p.x, p.y, H * 0.005, H * 0.005);
    }

    // Duets: pairs blink in their colour; found pairs are joined by a line of light.
    if (L.duets && L.duets.length) {
      let found = 0;
      for (const d of L.duets) {
        if (!d.a || !d.b) continue;
        const [ax, ay] = at(R, d.a), [bx, by] = at(R, d.b);
        if (d.done) {
          found++;
          ctx.globalCompositeOperation = 'lighter';
          ctx.strokeStyle = CC.withAlpha(d.color, 0.8); ctx.lineWidth = H * 0.004; ctx.shadowColor = d.color; ctx.shadowBlur = H * 0.02;
          ctx.beginPath(); ctx.moveTo(ax, ay); ctx.quadraticCurveTo((ax + bx) / 2, Math.min(ay, by) - H * 0.12, bx, by); ctx.stroke();
          ctx.shadowBlur = 0; ctx.globalCompositeOperation = 'source-over';
        }
        const pulse = d.done ? 1 : 0.5 + 0.5 * Math.sin(now / 160);
        for (const [x, y] of [[ax, ay], [bx, by]]) CC.glow(ctx, x, y, H * 0.03 * (0.6 + pulse * 0.6), d.color, 0.8);
        ctx.font = `${Math.round(H * 0.026)}px system-ui`; ctx.fillStyle = '#fff';
        ctx.fillText(d.mark, ax, ay - H * 0.035); ctx.fillText(d.mark, bx, by - H * 0.035);
      }
      ctx.font = `600 ${Math.round(H * 0.026)}px system-ui`;
      const msg = found ? `${found} of ${L.duets.length} pairs found each other` : 'Find the stranger with your sign';
      ctx.fillStyle = 'rgba(4,5,13,0.6)'; ctx.fillRect(W / 2 - ctx.measureText(msg).width / 2 - H * 0.02, top, ctx.measureText(msg).width + H * 0.04, H * 0.045);
      ctx.fillStyle = 'rgba(240,240,255,0.9)';
      ctx.fillText(msg, W / 2, top + H * 0.032);
      top += H * 0.06;
    }

    // Text cards (the "screen" route).
    const card = L.cards && L.cards[0];
    if (card) {
      card.t = (card.t || 0) + dt;
      if (card.t > 7) L.cards.shift();
      else {
        const k = Math.min(1, card.t / 0.4, (7 - card.t) / 0.5);
        const size = Math.min(H * 0.07, (W * 0.7) / Math.max(6, card.text.length * 0.5));
        ctx.font = `800 ${size}px system-ui`;
        const tw = Math.min(W * 0.8, ctx.measureText(card.text).width);
        const y = H * 0.8 + (1 - k) * H * 0.05;
        ctx.globalAlpha = Math.max(0, k);
        ctx.fillStyle = 'rgba(4,5,13,0.8)'; ctx.strokeStyle = card.color; ctx.lineWidth = H * 0.004;
        const pad = size * 0.6;
        ctx.beginPath(); ctx.roundRect ? ctx.roundRect(W / 2 - tw / 2 - pad, y - size, tw + pad * 2, size * 1.9, size * 0.4) : ctx.rect(W / 2 - tw / 2 - pad, y - size, tw + pad * 2, size * 1.9);
        ctx.fill(); ctx.stroke();
        ctx.fillStyle = '#fff'; ctx.shadowColor = card.color; ctx.shadowBlur = size * 0.4;
        ctx.fillText(card.text, W / 2, y + size * 0.3, W * 0.8);
        ctx.shadowBlur = 0; ctx.globalAlpha = 1;
      }
    }

    // Mapping: tell the room what's happening.
    if (L.mapping && now < L.mapping.until) {
      ctx.fillStyle = 'rgba(4,5,13,0.75)'; ctx.fillRect(0, H * 0.42, W, H * 0.14);
      ctx.font = `800 ${Math.round(H * 0.05)}px system-ui`; ctx.fillStyle = '#fff';
      ctx.fillText('Phones up, screens to the stage', W / 2, H * 0.5);
      ctx.font = `${Math.round(H * 0.024)}px system-ui`; ctx.fillStyle = '#c8ccf0';
      ctx.fillText('The show is finding where everyone is. Hold still for a few seconds.', W / 2, H * 0.54);
    }
    ctx.restore();
  }
  return { frame };
})();
