// Fit a card's words into the frame as large as possible.
// This exact algorithm is ported to the bridge (bridge/lyricviz/layout.py) and the Resolume
// plugin (resolume-plugin/src/Layout.h) so every output frames a card the same way.
// shared/layout_cases.json is checked against all three.
//
// measure(text) returns the advance width of `text` at font size 1.
// Coordinates are relative to the frame centre. Each line's `y` is its visual centre;
// renderers put the alphabetic baseline at y + BASELINE_SHIFT * size.

export const BASELINE_SHIFT = 0.35;
export const LINE_HEIGHT = 1.08;
export const TEXT_HEIGHT = 1.0;

function* compositions(n, parts) {
  // all ways to split n items into `parts` non-empty consecutive groups -> arrays of group sizes
  if (parts === 1) { yield [n]; return; }
  for (let first = 1; first <= n - parts + 1; first++) {
    for (const rest of compositions(n - first, parts - 1)) yield [first, ...rest];
  }
}

export function layoutCard(texts, layout, measure, box, opts = {}) {
  const maxLines = layout === 'word' ? Math.min(2, texts.length) : Math.min(opts.maxLines || 4, texts.length);
  const scale = opts.scale ?? 1;
  const widths = texts.map((t) => measure(t));
  const space = measure(' ');
  let best = null;
  for (let L = 1; L <= Math.max(1, maxLines); L++) {
    for (const comp of compositions(texts.length, L)) {
      let i = 0;
      let maxW = 0;
      const groups = comp.map((len) => {
        const g = [];
        let w = 0;
        for (let k = 0; k < len; k++, i++) { if (k) w += space; g.push(i); w += widths[i]; }
        maxW = Math.max(maxW, w);
        return { idx: g, w };
      });
      const h = (L - 1) * LINE_HEIGHT + TEXT_HEIGHT;
      const size = Math.min(box.w / Math.max(maxW, 1e-6), box.h / h);
      // More lines only if clearly bigger (>4%); same line count: bigger, then more balanced.
      const better = !best
        || (L > best.L ? size > best.size * 1.04 : size > best.size + 1e-9)
        || (L === best.L && Math.abs(size - best.size) <= 1e-9 && maxW < best.maxW - 1e-9);
      if (better) best = { size, groups, L, maxW };
    }
  }
  const size = best.size * scale;
  const lines = best.groups.map((g, k) => {
    const lw = g.w * size;
    let x = -lw / 2;
    const words = g.idx.map((wi, n) => {
      if (n) x += space * size;
      const w = { i: wi, text: texts[wi], x, w: widths[wi] * size };
      x += widths[wi] * size;
      return w;
    });
    return { y: (k - (best.L - 1) / 2) * LINE_HEIGHT * size, w: lw, words };
  });
  return { size, lines };
}

export function applyCase(text, mode) {
  if (mode === 'upper') return text.toUpperCase();
  if (mode === 'lower') return text.toLowerCase();
  return text;
}
