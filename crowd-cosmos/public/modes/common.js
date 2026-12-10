// Shared drawing and audio helpers for screen modes. Each mode registers itself on window.CCModes.
window.CCModes = window.CCModes || {};
window.CC = (function () {
  function emptyState() {
    return { t: Date.now(), count: 0, energy: 0, tilt: { x: 0, y: 0 }, stars: [], ripples: [], constellations: [], voices: [], chord: { tones: [], name: '' }, hearts: [], bpm: 0, signs: new Array(12).fill(0), currentSign: null };
  }

  const ELEMENT_COLORS = { fire: '#ff7a45', earth: '#9bd46a', air: '#8be9ff', water: '#7b8cff' };
  const signElement = (i) => ['fire', 'earth', 'air', 'water'][i % 4];
  const PLANET_COLORS = {
    Sun: '#ffd36b', Moon: '#e8ecff', Mercury: '#7ff0d0', Venus: '#ff9ccf', Mars: '#ff5a4a',
    Jupiter: '#b48cff', Saturn: '#c9b27a', Uranus: '#6fe3ff', Neptune: '#5c7dff',
  };

  function glow(ctx, x, y, r, color, alpha) {
    const g = ctx.createRadialGradient(x, y, 0, x, y, r);
    g.addColorStop(0, withAlpha(color, alpha == null ? 1 : alpha));
    g.addColorStop(0.35, withAlpha(color, (alpha == null ? 1 : alpha) * 0.35));
    g.addColorStop(1, withAlpha(color, 0));
    ctx.fillStyle = g;
    ctx.beginPath();
    ctx.arc(x, y, r, 0, Math.PI * 2);
    ctx.fill();
  }

  function withAlpha(color, a) {
    if (color.startsWith('#')) {
      const n = parseInt(color.slice(1), 16);
      return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
    }
    if (color.startsWith('hsl(')) return color.replace('hsl(', 'hsla(').replace(')', `,${a})`);
    return color;
  }

  function fadeCanvas(ctx, w, h, alpha, color) {
    ctx.globalCompositeOperation = 'source-over';
    ctx.fillStyle = color ? withAlpha(color, alpha) : `rgba(0,0,0,${alpha})`;
    ctx.fillRect(0, 0, w, h);
  }

  function text(ctx, str, x, y, size, color, align, weight) {
    ctx.font = `${weight || 600} ${size}px system-ui, -apple-system, "Segoe UI", sans-serif`;
    ctx.textAlign = align || 'center';
    ctx.textBaseline = 'middle';
    ctx.fillStyle = color || '#fff';
    ctx.fillText(str, x, y);
  }

  // Audio graph: sources -> (dry + reverb) -> compressor -> master.
  function makeAudio() {
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    const master = ctx.createGain();
    master.gain.value = 0.9;
    const comp = ctx.createDynamicsCompressor();
    comp.threshold.value = -18; comp.ratio.value = 4;
    master.connect(comp).connect(ctx.destination);
    const reverb = ctx.createConvolver();
    reverb.buffer = impulse(ctx, 3.5, 2.2);
    const wet = ctx.createGain();
    wet.gain.value = 0.55;
    reverb.connect(wet).connect(master);
    const bus = ctx.createGain(); // modes connect here
    bus.connect(master);
    bus.connect(reverb);
    return { ctx, master, bus, reverb };
  }
  function impulse(ctx, seconds, decay) {
    const len = Math.floor(ctx.sampleRate * seconds);
    const buf = ctx.createBuffer(2, len, ctx.sampleRate);
    for (let ch = 0; ch < 2; ch++) {
      const d = buf.getChannelData(ch);
      for (let i = 0; i < len; i++) d[i] = (Math.random() * 2 - 1) * Math.pow(1 - i / len, decay);
    }
    return buf;
  }

  // Soft bell for events (aspects going exact, constellations forming).
  function chime(audio, hz, gain, pan) {
    if (!audio) return;
    const { ctx, bus } = audio;
    const t = ctx.currentTime;
    const out = ctx.createGain();
    out.gain.setValueAtTime(0, t);
    out.gain.linearRampToValueAtTime(gain || 0.12, t + 0.01);
    out.gain.exponentialRampToValueAtTime(0.0001, t + 3);
    let node = out;
    if (ctx.createStereoPanner) { const p = ctx.createStereoPanner(); p.pan.value = pan || 0; out.connect(p); node = p; }
    node.connect(bus);
    [1, 2.76, 5.4].forEach((m, i) => {
      const o = ctx.createOscillator();
      o.type = 'sine';
      o.frequency.value = hz * m;
      const g = ctx.createGain();
      g.gain.value = [1, 0.35, 0.12][i];
      o.connect(g).connect(out);
      o.start(t);
      o.stop(t + 3.1);
    });
  }

  // Ages a value toward a target smoothly (frame-rate independent).
  const approach = (cur, target, rate, dt) => cur + (target - cur) * (1 - Math.exp(-rate * dt));

  // Ripples arrive in every state update until they expire; return only the ones not seen yet.
  // `seen` is a Map kept by the caller (key -> local time first seen).
  function newRipples(s, seen) {
    const now = performance.now();
    const fresh = [];
    for (const r of s.ripples) {
      if (r.age > 400) continue;
      const key = r.x + ':' + r.y;
      const at = seen.get(key);
      if (at != null && now - at < 600) continue;
      seen.set(key, now);
      fresh.push(r);
    }
    if (seen.size > 400) for (const [k, at] of seen) if (now - at > 2000) seen.delete(k);
    return fresh;
  }

  return { newRipples, emptyState, ELEMENT_COLORS, signElement, PLANET_COLORS, glow, withAlpha, fadeCanvas, text, makeAudio, chime, approach };
})();
