// Shared plumbing for the Earth feeds pieces: canvas, live/simulated badge, fetching with
// timeouts, a sound button, and a tiny seeded random for simulators.
// Every piece reads live public data in the viewer's browser. When a feed can't be reached
// (offline, blocked, rate-limited) it falls back to a simulator and the badge says so.
window.Earth = (function () {
  const q = new URLSearchParams(location.search);
  const forceSim = q.get('sim') === '1';

  function setup(opts) {
    document.title = opts.title + ' · Earth feeds';
    const canvas = document.createElement('canvas');
    document.body.appendChild(canvas);
    const ctx = canvas.getContext('2d');
    const css = document.createElement('style');
    css.textContent = `
      html,body{margin:0;height:100%;background:#000;overflow:hidden;color:#eef0ff;font:15px/1.4 system-ui,-apple-system,"Segoe UI",sans-serif}
      canvas{position:fixed;inset:0;width:100vw;height:100vh}
      .e-title{position:fixed;left:2.2vw;bottom:2.2vw;max-width:60vw;text-shadow:0 0 1vw #000}
      .e-title b{display:block;font-size:2.2vw;margin-bottom:.3vw}
      .e-title span{font-size:1.15vw;opacity:.75}
      .e-badge{position:fixed;left:2.2vw;top:2vw;font-size:1vw;padding:.4vw .8vw;border-radius:99px;background:#0009;border:1px solid #fff3;display:flex;gap:.5vw;align-items:center}
      .e-badge i{width:.6vw;height:.6vw;border-radius:50%;background:#888;display:inline-block}
      .e-badge.live i{background:#4dff9a;box-shadow:0 0 .6vw #4dff9a}
      .e-badge.sim i{background:#ffb36b}
      .e-stats{position:fixed;right:2.2vw;top:2vw;text-align:right;font-size:1vw;opacity:.8;line-height:1.6;text-shadow:0 0 .6vw #000}
      .e-stats b{font-size:1.6vw}
      .e-sound{position:fixed;right:2.2vw;bottom:2.2vw;font:inherit;font-size:1vw;padding:.6vw 1vw;border-radius:.6vw;border:1px solid #fff4;background:#0008;color:#fff;cursor:pointer}
      .noui .e-title,.noui .e-badge,.noui .e-stats,.noui .e-sound{display:none}
      a{color:#8be9ff}`;
    document.head.appendChild(css);
    if (q.get('ui') === '0') document.body.classList.add('noui');
    const title = el('div', 'e-title', `<b>${opts.title}</b><span>${opts.subtitle}</span>`);
    const badge = el('div', 'e-badge', '<i></i><span>Connecting…</span>');
    const stats = el('div', 'e-stats', '');
    let W = 0, H = 0;
    const dprMax = +(q.get('dpr') || 1.5);
    function resize() {
      const dpr = Math.min(devicePixelRatio || 1, dprMax);
      W = canvas.width = Math.floor(innerWidth * dpr);
      H = canvas.height = Math.floor(innerHeight * dpr);
      if (opts.onResize) opts.onResize(W, H);
    }
    addEventListener('resize', resize);
    addEventListener('keydown', (e) => {
      if (e.key === 'f' && document.documentElement.requestFullscreen) document.documentElement.requestFullscreen();
      if (e.key === 'h') document.body.classList.toggle('noui');
    });
    resize();

    let audio = null;
    if (opts.sound) {
      const btn = el('button', 'e-sound', 'Sound on');
      btn.onclick = () => {
        if (!audio) {
          const actx = new (window.AudioContext || window.webkitAudioContext)();
          const master = actx.createGain(); master.gain.value = 0.8;
          const comp = actx.createDynamicsCompressor();
          master.connect(comp).connect(actx.destination);
          const reverb = actx.createConvolver();
          const len = actx.sampleRate * 3;
          const buf = actx.createBuffer(2, len, actx.sampleRate);
          for (let c = 0; c < 2; c++) { const d = buf.getChannelData(c); for (let i = 0; i < len; i++) d[i] = (Math.random() * 2 - 1) * Math.pow(1 - i / len, 2.5); }
          reverb.buffer = buf;
          const wet = actx.createGain(); wet.gain.value = 0.4;
          reverb.connect(wet).connect(master);
          const bus = actx.createGain(); bus.connect(master); bus.connect(reverb);
          audio = { ctx: actx, master, bus };
          api.audio = audio;
          if (opts.onSound) opts.onSound(audio);
          btn.textContent = 'Sound off';
        } else {
          const on = audio.master.gain.value < 0.01;
          audio.master.gain.setTargetAtTime(on ? 0.8 : 0, audio.ctx.currentTime, 0.1);
          btn.textContent = on ? 'Sound off' : 'Sound on';
        }
      };
      if (q.get('ui') === '0') btn.style.display = 'none';
    }

    let last = performance.now(), lastStats = '';
    function loop(t) {
      const dt = Math.max(0, Math.min(0.1, (t - last) / 1000)); last = t;
      opts.frame(ctx, W, H, dt, t / 1000);
      requestAnimationFrame(loop);
    }
    requestAnimationFrame(loop);

    const api = {
      ctx, canvas, audio: null,
      get W() { return W; }, get H() { return H; },
      // mode: 'live' or 'sim'. text: source line.
      status(mode, text) {
        badge.className = 'e-badge ' + (mode === 'live' ? 'live' : 'sim');
        badge.querySelector('span').textContent = text;
      },
      stats(html) { if (html !== lastStats) { lastStats = html; stats.innerHTML = html; } },
    };
    return api;
  }

  function el(tag, cls, html) {
    const e = document.createElement(tag);
    e.className = cls;
    e.innerHTML = html;
    document.body.appendChild(e);
    return e;
  }

  async function fetchJSON(url, ms) {
    if (forceSim) throw new Error('simulation forced');
    const ctl = new AbortController();
    const timer = setTimeout(() => ctl.abort(), ms || 8000);
    try {
      const r = await fetch(url, { signal: ctl.signal, cache: 'no-store' });
      if (!r.ok) throw new Error('HTTP ' + r.status);
      return await r.json();
    } finally {
      clearTimeout(timer);
    }
  }

  function rng(seed) {
    let s = (seed >>> 0) || 1;
    return () => { s = (s * 1664525 + 1013904223) >>> 0; return s / 4294967296; };
  }

  function ago(ms) {
    const s = Math.round(ms / 1000);
    if (s < 60) return `${s}s ago`;
    if (s < 3600) return `${Math.round(s / 60)} min ago`;
    return `${Math.round(s / 3600)} h ago`;
  }

  // Equirectangular projection helpers.
  const proj = (lon, lat, W, H) => ({ x: (lon + 180) / 360 * W, y: (90 - lat) / 180 * H });

  return { setup, fetchJSON, rng, ago, proj, forceSim, params: q };
})();
