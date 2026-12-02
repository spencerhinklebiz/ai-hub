// Regenerates shared/layout_cases.json from the JS layout (the reference implementation).
import fs from 'node:fs';
import { layoutCard } from '../web/js/layout.js';
const advances = { default: 0.55, ' ': 0.25, I: 0.25, W: 0.9, M: 0.85, '.': 0.2 };
const defs = [
  { name: 'single word', words: ['FIRE'], layout: 'word', box: { w: 1780, h: 920 } },
  { name: 'two merged words', words: ['IN', 'THE', 'DARK'], layout: 'word', box: { w: 1780, h: 920 } },
  { name: 'five word phrase', words: 'WALKING DOWN THE EMPTY STREET'.split(' '), layout: 'phrase', box: { w: 1780, h: 920 } },
  { name: 'portrait phone', words: 'WE WERE BURNING THROUGH THE NIGHT'.split(' '), layout: 'phrase', box: { w: 700, h: 1500 } },
  { name: 'long line', words: 'EVERY WINDOW HOLDING SOMEONE ELSE\'S STORY TONIGHT'.split(' '), layout: 'line', box: { w: 1780, h: 920 }, scale: 0.8 },
  { name: 'narrow word', words: ['I'], layout: 'word', box: { w: 1780, h: 920 } },
];
const out = defs.map((d) => {
  const measure = (t) => [...t].reduce((a, ch) => a + (advances[ch] ?? advances.default), 0);
  const r = layoutCard(d.words, d.layout, measure, d.box, { scale: d.scale ?? 1 });
  return { ...d, advances, expect: { size: r.size, lines: r.lines.map((l) => l.words.map((w) => w.i)), xs: r.lines.map((l) => l.words.map((w) => w.x)), ys: r.lines.map((l) => l.y) } };
});
fs.writeFileSync(new URL('./layout_cases.json', import.meta.url), JSON.stringify(out, null, 1));
console.log(out.map((o) => `${o.name}: ${o.expect.size.toFixed(2)} ${JSON.stringify(o.expect.lines)}`).join('\n'));

// Kinetic placement: every renderer must place card N the same way.
import { cardMotion, rand01 } from '../web/js/motion.js';
const motion = {
  rand: [0, 1, 2, 7, 12345, 4294967295, 99999999].map((s) => ({ seed: s, r: rand01(s) })),
  cards: [[0, 'word'], [1, 'phrase'], [2, 'word'], [17, 'line'], [255, 'phrase'], [100000, 'word']].map(([id, layout]) => ({ id, layout, expect: cardMotion(id, layout, 'kinetic') })),
};
fs.writeFileSync(new URL('./motion_cases.json', import.meta.url), JSON.stringify(motion, null, 1));
console.log(`motion: ${motion.cards.length} cards`);
