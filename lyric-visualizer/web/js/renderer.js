// Canvas renderer. Same look as the bridge's NDI renderer and the Resolume plugin.
import { layoutCard, applyCase, BASELINE_SHIFT } from './layout.js';
import { cardMotion } from './motion.js';

export const DEFAULT_STYLE = {
  fontMode: 'pack', pack: 'Bold', font: 'Anton', shuffleSet: [],
  case: 'upper', reveal: 'build', anim: 'pop',
  color: '#ffffff', accent: '#ffd23f', bg: 'black',
  size: 0.9, margin: 0.07, pulse: 0.5, glow: 0, motion: 'center',
};

const ease = (x) => 1 - Math.pow(1 - Math.min(1, Math.max(0, x)), 3);

/** Animation state shared by all renderers. a = seconds since the card appeared. */
export function cardAnim(anim, a, boxH) {
  switch (anim) {
    case 'pop': return { alpha: Math.min(1, a / 0.08), scale: 1 + 0.12 * Math.pow(Math.max(0, 1 - a / 0.18), 2), dy: 0 };
    case 'fade': return { alpha: Math.min(1, a / 0.25), scale: 1, dy: 0 };
    case 'slide': return { alpha: Math.min(1, a / 0.15), scale: 1, dy: 0.06 * boxH * (1 - ease(a / 0.25)) };
    case 'zoom': return { alpha: Math.min(1, a / 0.15), scale: 0.85 + 0.15 * ease(a / 0.3), dy: 0 };
    default: return { alpha: 1, scale: 1, dy: 0 };
  }
}

/** Opacity of word k given the reveal mode, the current word and when each word appeared. */
export function wordAlpha(reveal, layout, k, cur, since) {
  if (layout === 'word' || reveal === 'all') return 1;
  if (k <= cur) return reveal === 'build' ? Math.min(1, since / 0.08) : 1;
  return reveal === 'karaoke' ? 0.3 : 0;
}

export class Renderer {
  constructor(canvas) {
    this.canvas = canvas;
    this.ctx = canvas.getContext('2d');
    this.style = { ...DEFAULT_STYLE };
    this.card = null;
    this.font = 'Anton';
    this.word = -1;
    this.wordTimes = [];
    this.shownAt = 0;
    this.level = 0;
    this.lvl = 0;
    this.layout = null;
    this.layoutKey = '';
    this.hint = '';
  }
  setStyle(s) { Object.assign(this.style, s); this.layoutKey = ''; }
  showCard(card, font) {
    this.card = card;
    this.font = font || this.font;
    this.shownAt = performance.now() / 1000;
    this.word = -1;
    this.wordTimes = [];
    this.layoutKey = '';
  }
  setWord(i) {
    const now = performance.now() / 1000;
    for (let k = this.word + 1; k <= i; k++) this.wordTimes[k] = now;
    this.word = i;
  }
  setLevel(v) { this.level = v; }
  resize() {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const w = Math.round(this.canvas.clientWidth * dpr);
    const h = Math.round(this.canvas.clientHeight * dpr);
    if (this.canvas.width !== w || this.canvas.height !== h) { this.canvas.width = w; this.canvas.height = h; this.layoutKey = ''; }
  }
  draw() {
    this.resize();
    const { ctx, canvas, style } = this;
    const W = canvas.width;
    const H = canvas.height;
    ctx.clearRect(0, 0, W, H);
    if (style.bg !== 'transparent') {
      ctx.fillStyle = style.bg === 'green' ? '#00b140' : style.bg === 'black' ? '#000' : style.bg;
      ctx.fillRect(0, 0, W, H);
    }
    this.lvl += (this.level - this.lvl) * 0.35;
    if (!this.card) {
      if (this.hint) {
        ctx.fillStyle = 'rgba(255,255,255,0.35)';
        ctx.font = `${Math.round(H * 0.035)}px Inter, system-ui, sans-serif`;
        ctx.textAlign = 'center';
        ctx.fillText(this.hint, W / 2, H / 2);
        ctx.textAlign = 'left';
      }
      return;
    }
    const box = { w: W * (1 - 2 * style.margin), h: H * (1 - 2 * style.margin) };
    const key = `${this.card.id}|${this.font}|${style.case}|${W}x${H}|${style.size}|${style.margin}`;
    if (key !== this.layoutKey) {
      const fam = `"${this.font}"`;
      ctx.font = `100px ${fam}`;
      const measure = (t) => ctx.measureText(t).width / 100;
      const texts = this.card.words.map((w) => applyCase(w.text, style.case));
      this.layout = layoutCard(texts, this.card.layout, measure, box, { scale: style.size });
      this.layoutKey = key;
    }
    const now = performance.now() / 1000;
    const an = cardAnim(style.anim, now - this.shownAt, box.h);
    const pulse = 1 + style.pulse * this.lvl * 0.1;
    const L = this.layout;
    const mo = cardMotion(this.card.id, this.card.layout, style.motion);
    const s = an.scale * pulse * mo.scale;
    ctx.save();
    ctx.translate(W / 2 + mo.dx * box.w, H / 2 + mo.dy * box.h + an.dy);
    ctx.rotate(mo.rot);
    ctx.scale(s, s);
    ctx.font = `${L.size}px "${this.font}"`;
    ctx.textBaseline = 'alphabetic';
    if (style.glow > 0) { ctx.shadowBlur = L.size * 0.25 * style.glow; }
    for (const line of L.lines) {
      for (const w of line.words) {
        const a = an.alpha * wordAlpha(style.reveal, this.card.layout, w.i, this.word, now - (this.wordTimes[w.i] || now));
        if (a <= 0.001) continue;
        const col = this.card.words[w.i].emph ? style.accent : style.color;
        ctx.globalAlpha = a;
        ctx.fillStyle = col;
        if (style.glow > 0) ctx.shadowColor = col;
        ctx.fillText(w.text, w.x, line.y + BASELINE_SHIFT * L.size);
      }
    }
    ctx.restore();
  }
}
