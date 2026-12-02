// Turns timed lyric lines into "cards": what is on screen at once.
// A card is one word filling the screen, or a phrase of up to ~5 words, or a whole line.
// In Auto the choice follows the song: fast verses read as phrases, choruses and held notes
// hit as single words, and a run of one style is broken up so the screen keeps changing.

import { normWord, syllables } from './lyrics.js';

export const STOP = new Set(('a an the and or but so to of in on at by for from with as is am are was were be been ' +
  'i im ive id ill me my you youre your we our us he his him she her it its they them their this that ' +
  'do dont did not no if then than when just oh ooh ah yeah uh la na hey').split(' '));

export const MODES = ['auto', 'phrase', 'word', 'line'];

function isStop(w) { return STOP.has(normWord(w.text)); }

/** Split a list of words into chunks of at most `max`, preferring punctuation and not ending on a stop word. */
export function chunkPhrase(words, max = 5, min = 2) {
  const out = [];
  let i = 0;
  while (i < words.length) {
    const left = words.length - i;
    if (left <= max) { out.push(words.slice(i)); break; }
    // Aim for balanced chunks: 7 words -> 4+3, not 5+2.
    const parts = Math.ceil(left / max);
    const target = Math.ceil(left / parts);
    let best = target;
    let bestScore = -Infinity;
    for (let n = Math.max(min, target - 1); n <= Math.min(max, left - min); n++) {
      const last = words[i + n - 1];
      let s = -Math.abs(n - target);
      if (/[,;:.!?)]$/.test(last.text)) s += 3;
      if (isStop(last)) s -= 2.5;
      const gap = words[i + n].start - last.end;
      if (gap > 0.25) s += 2;
      if (s > bestScore) { bestScore = s; best = n; }
    }
    out.push(words.slice(i, i + best));
    i += best;
  }
  return out;
}

/** Single words, but function words ride along with the next word ("in the" + "DARK" -> "in the DARK"?).
 *  In `strict` mode every word is its own card except ones too short to read (< minDur). */
export function chunkWords(words, { strict = false, minDur = 0.16 } = {}) {
  const out = [];
  let pending = [];
  for (let k = 0; k < words.length; k++) {
    const w = words[k];
    pending.push(w);
    const dur = w.end - w.start;
    const last = k === words.length - 1;
    const punct = /[,;:.!?)]$/.test(w.text);
    // "hold on," -> the function word closes the previous card instead of opening the next one
    if (!strict && isStop(w) && pending.length === 1 && (punct || last) && out.length && out[out.length - 1].length < 3) {
      out[out.length - 1].push(w);
      pending = [];
      continue;
    }
    const hold = strict ? dur < minDur && pending.length < 2 : isStop(w) && pending.length < 3 && !punct;
    if (!last && hold) continue;
    out.push(pending);
    pending = [];
  }
  if (pending.length) out.push(pending);
  return out;
}

function lineKey(l) { return l.words.map((w) => normWord(w.text)).join(' '); }

/** Find repeated lines (chorus / hook) and the hook word. */
export function sections(lines) {
  const counts = new Map();
  for (const l of lines) counts.set(lineKey(l), (counts.get(lineKey(l)) || 0) + 1);
  const wordCounts = new Map();
  lines.forEach((l) => {
    if (counts.get(lineKey(l)) < 2) return;
    for (const w of l.words) {
      const n = normWord(w.text);
      if (n.length > 2 && !STOP.has(n)) wordCounts.set(n, (wordCounts.get(n) || 0) + 1);
    }
  });
  let hook = '';
  let hookN = 0;
  for (const [w, n] of wordCounts) if (n > hookN) { hook = w; hookN = n; }
  return { repeated: lines.map((l) => counts.get(lineKey(l)) >= 2), hook: hookN >= 3 ? hook : '' };
}

/**
 * Build cards from timed lines.
 * opts.mode: 'auto' | 'phrase' | 'word' | 'line'; opts.maxWords (phrase size, default 5)
 * Returns [{id, start, end, layout, words:[{text,start,end,emph}], chorus, line}]
 */
export function buildCards(lines, opts = {}) {
  const mode = opts.mode || 'auto';
  const maxWords = opts.maxWords || 5;
  const maxHold = opts.maxHold ?? 2.0;
  const { repeated, hook } = sections(lines);
  const cards = [];
  let runPhrase = 0;

  const push = (words, layout, li, extra = {}) => {
    if (!words.length) return;
    const ws = words.map((w) => ({ text: w.text, start: w.start, end: w.end, emph: !!w.emph || (hook && normWord(w.text) === hook) }));
    cards.push({ id: 0, start: ws[0].start, end: ws[ws.length - 1].end, layout, words: ws, chorus: !!repeated[li], line: li, ...extra });
    runPhrase = layout === 'word' ? 0 : runPhrase + 1;
  };

  lines.forEach((line, li) => {
    const words = line.words;
    const dur = Math.max(0.01, line.end - line.start);
    const rate = words.length / dur;
    const nextStart = li + 1 < lines.length ? lines[li + 1].start : Infinity;
    const gapAfter = nextStart - line.end;

    if (mode === 'line') {
      if (words.length <= 9) push(words, 'line', li);
      else chunkPhrase(words, Math.ceil(words.length / 2), 3).forEach((c) => push(c, 'line', li));
      return;
    }
    if (mode === 'phrase') { chunkPhrase(words, maxWords).forEach((c) => push(c, 'phrase', li)); return; }
    if (mode === 'word') { chunkWords(words, { strict: true }).forEach((c) => push(c, 'word', li)); return; }

    // ---- auto ----
    const held = (w, k) => w.end - w.start >= 0.75 || (k === words.length - 1 && gapAfter >= 1.2 && w.end - w.start >= 0.45);
    if (words.length <= 2 || (repeated[li] && rate < 2.6) || (runPhrase >= 6 && rate < 3.2)) {
      // Hits: one word at a time (function words ride with the next word).
      chunkWords(words).forEach((c) => {
        if (held(c[c.length - 1], words.indexOf(c[c.length - 1]))) c[c.length - 1].emph = true;
        push(c, 'word', li);
      });
      return;
    }
    // Phrases, with held notes broken out as their own full-screen word.
    let buf = [];
    const flush = () => { chunkPhrase(buf, rate >= 3 ? maxWords : Math.min(maxWords, 4)).forEach((c) => push(c, 'phrase', li)); buf = []; };
    words.forEach((w, k) => {
      if (held(w, k) && !isStop(w) && words.length > 3) {
        flush();
        push([{ ...w, emph: true }], 'word', li);
      } else buf.push(w);
    });
    flush();
  });

  // Timing: each card holds until the next one starts, but not forever across gaps.
  cards.forEach((c, i) => {
    c.id = i;
    const next = cards[i + 1];
    const hold = Math.min(maxHold, Math.max(0.35, (c.end - c.start) * 0.5));
    c.end = next ? Math.min(next.start, c.end + hold) : c.end + hold;
    if (c.end <= c.start) c.end = c.start + 0.05;
  });
  return cards;
}

/** Index of the card showing at time t, or -1 between cards. */
export function cardAt(cards, t) {
  let lo = 0;
  let hi = cards.length - 1;
  let found = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (cards[mid].start <= t) { found = mid; lo = mid + 1; } else hi = mid - 1;
  }
  if (found >= 0 && t < cards[found].end) return found;
  return -1;
}

/** Index of the last word sung in a card at time t (-1 before the first). */
export function wordAt(card, t) {
  let k = -1;
  card.words.forEach((w, i) => { if (w.start <= t + 0.02) k = i; });
  return k;
}

// ---------------------------------------------------------------- fonts

export const FONTS = [
  { name: 'Anton', file: 'Anton.ttf', role: 'impact' },
  { name: 'Bebas Neue', file: 'BebasNeue.ttf', role: 'impact' },
  { name: 'Archivo Black', file: 'ArchivoBlack.ttf', role: 'impact' },
  { name: 'Bungee', file: 'Bungee.ttf', role: 'impact' },
  { name: 'Rubik Mono One', file: 'RubikMonoOne.ttf', role: 'impact' },
  { name: 'Monoton', file: 'Monoton.ttf', role: 'impact' },
  { name: 'Oswald', file: 'Oswald.ttf', role: 'phrase' },
  { name: 'Inter', file: 'Inter.ttf', role: 'phrase' },
  { name: 'Playfair Display', file: 'PlayfairDisplay.ttf', role: 'phrase' },
  { name: 'Abril Fatface', file: 'AbrilFatface.ttf', role: 'impact' },
  { name: 'Righteous', file: 'Righteous.ttf', role: 'phrase' },
  { name: 'Space Mono', file: 'SpaceMono.ttf', role: 'phrase' },
  { name: 'Permanent Marker', file: 'PermanentMarker.ttf', role: 'hand' },
  { name: 'Caveat', file: 'Caveat.ttf', role: 'hand' },
  { name: 'Pacifico', file: 'Pacifico.ttf', role: 'hand' },
  { name: 'Press Start 2P', file: 'PressStart2P.ttf', role: 'retro' },
];

// Packs: [single-word font, phrase font, chorus phrase font]
export const PACKS = {
  Bold: ['Anton', 'Inter', 'Archivo Black'],
  Editorial: ['Abril Fatface', 'Playfair Display', 'Abril Fatface'],
  Street: ['Permanent Marker', 'Bebas Neue', 'Permanent Marker'],
  Retro: ['Monoton', 'Righteous', 'Press Start 2P'],
  Clean: ['Bebas Neue', 'Oswald', 'Inter'],
  Handwritten: ['Pacifico', 'Caveat', 'Permanent Marker'],
  Mono: ['Rubik Mono One', 'Space Mono', 'Rubik Mono One'],
  Mixtape: ['Bungee', 'Oswald', 'Anton'],
};

function hash(n) { let x = (n + 1) * 2654435761; x ^= x >>> 13; return Math.abs(x) >>> 0; }

/**
 * Which font a card uses.
 * style.fontMode: 'single' (style.font), 'pack' (style.pack), 'shuffle' (style.shuffleSet or all)
 */
export function fontFor(card, style) {
  const mode = style.fontMode || 'pack';
  if (mode === 'single') return style.font || 'Anton';
  if (mode === 'shuffle') {
    const set = style.shuffleSet && style.shuffleSet.length ? style.shuffleSet : FONTS.map((f) => f.name);
    // Change font per card for single words, per line for phrases (less jumpy to read).
    const key = card.layout === 'word' ? card.id : card.line * 7919;
    return set[hash(key) % set.length];
  }
  const pack = PACKS[style.pack] || PACKS.Bold;
  if (card.layout === 'word') return pack[0];
  return card.chorus ? pack[2] : pack[1];
}
