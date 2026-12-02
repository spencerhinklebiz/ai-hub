// Lyrics parsing and word timing.
// Accepts LRC ("[mm:ss.xx] line"), enhanced LRC with word stamps ("<mm:ss.xx> word"),
// or plain text (one line per line, no times). Pure module: runs in the browser and in node tests.

const TIME = /\[(\d{1,3}):(\d{1,2}(?:[.:]\d{1,3})?)\]/g;
const WORD_TIME = /<(\d{1,3}):(\d{1,2}(?:[.:]\d{1,3})?)>/g;
const META = /^\[(ti|ar|al|by|offset|length|re|ve):(.*)\]\s*$/i;

function toSec(m, s) {
  return parseInt(m, 10) * 60 + parseFloat(String(s).replace(':', '.'));
}

export function syllables(word) {
  const w = word.toLowerCase().replace(/[^a-z']/g, '');
  if (!w) return 1;
  if (w.length <= 3) return 1;
  const groups = w.replace(/(?:[^laeiouy]es|ed|[^laeiouy]e)$/, '').replace(/^y/, '').match(/[aeiouy]{1,2}/g);
  return Math.max(1, groups ? groups.length : 1);
}

function splitWords(text) {
  return text.split(/\s+/).map((w) => w.trim()).filter(Boolean);
}

/** Parse lyrics text. Returns { lines: [{t, text, words:[{text, t}]}], synced, meta }. */
export function parseLyrics(src) {
  const meta = {};
  const lines = [];
  let offset = 0;
  for (const raw of String(src || '').replace(/\r/g, '').split('\n')) {
    const m = raw.match(META);
    if (m) {
      meta[m[1].toLowerCase()] = m[2].trim();
      if (m[1].toLowerCase() === 'offset') offset = (parseInt(m[2], 10) || 0) / 1000;
      continue;
    }
    const stamps = [];
    let t;
    TIME.lastIndex = 0;
    while ((t = TIME.exec(raw))) stamps.push(toSec(t[1], t[2]));
    const body = raw.replace(TIME, '').trim();
    if (!stamps.length && !body) continue;
    // word-level stamps
    const words = [];
    if (WORD_TIME.test(body)) {
      WORD_TIME.lastIndex = 0;
      const parts = body.split(WORD_TIME); // [pre, m, s, text, m, s, text...]
      for (const w of splitWords(parts[0])) words.push({ text: w, t: null });
      for (let i = 1; i + 2 < parts.length + 1; i += 3) {
        const wt = toSec(parts[i], parts[i + 1]);
        const ws = splitWords(parts[i + 2] || '');
        ws.forEach((w, k) => words.push({ text: w, t: k === 0 ? wt : null }));
      }
    } else {
      for (const w of splitWords(body)) words.push({ text: w, t: null });
    }
    const text = words.map((w) => w.text).join(' ');
    if (stamps.length) for (const s of stamps) lines.push({ t: s, text, words: words.map((w) => ({ ...w })) });
    else lines.push({ t: null, text, words });
  }
  const synced = lines.some((l) => l.t !== null);
  if (synced) {
    lines.sort((a, b) => (a.t ?? 0) - (b.t ?? 0));
    if (offset) for (const l of lines) {
      if (l.t !== null) l.t -= offset;
      for (const w of l.words) if (w.t !== null) w.t -= offset;
    }
  }
  return { lines, synced, meta };
}

/**
 * Give every word a start and end time. Lines without times (plain text) get times from
 * an assumed pace so the lyrics can still be stepped through by tapping.
 * Returns lines: [{start, end, text, words:[{text, start, end}]}] (empty lines dropped,
 * but they still end the line before them: an empty LRC line means "instrumental here").
 */
export function timeWords(parsed, { pace = 2.6, maxWordDur = 1.6 } = {}) {
  const src = parsed.lines;
  // Plain text: lay out at a steady pace with a 1 s breath between lines.
  if (!parsed.synced) {
    let t = 0;
    for (const l of src) {
      l.t = t;
      t += Math.max(1.2, l.words.length / pace) + 1.0;
    }
  }
  const out = [];
  for (let i = 0; i < src.length; i++) {
    const l = src[i];
    if (!l.words.length) continue;
    const next = src.slice(i + 1).find((n) => n.t !== null && n.t > l.t);
    const natural = l.words.reduce((a, w) => a + syllables(w.text), 0) / (pace * 1.4) + 0.6;
    let end = next ? next.t : l.t + natural + 1.5;
    // Don't stretch a short line across a long instrumental gap.
    end = Math.min(end, l.t + Math.max(natural * 1.6, 2.5));
    const words = l.words;
    // Fill missing word stamps by syllable weight between known stamps.
    const known = words.map((w, k) => (k === 0 && w.t === null ? l.t : w.t));
    const anchors = [];
    known.forEach((t, k) => { if (t !== null) anchors.push(k); });
    const timed = words.map((w) => ({ text: w.text, start: 0, end: 0 }));
    for (let a = 0; a < anchors.length; a++) {
      const k0 = anchors[a];
      const k1 = a + 1 < anchors.length ? anchors[a + 1] : words.length;
      const t0 = known[k0];
      const t1 = k1 < words.length ? known[k1] : end;
      const weights = [];
      for (let k = k0; k < k1; k++) weights.push(syllables(words[k].text) + (/[,;:.!?]$/.test(words[k].text) ? 0.6 : 0.25));
      const total = weights.reduce((x, y) => x + y, 0) || 1;
      let t = t0;
      for (let k = k0; k < k1; k++) {
        const d = ((t1 - t0) * weights[k - k0]) / total;
        timed[k].start = t;
        timed[k].end = t + d;
        t += d;
      }
    }
    // A sung word rarely lasts longer than maxWordDur unless it's the held last word.
    for (let k = 0; k < timed.length - 1; k++) {
      if (timed[k].end - timed[k].start > maxWordDur && !known[k + 1]) {
        const spare = timed[k].end - timed[k].start - maxWordDur;
        timed[k].end -= spare;
        timed[k + 1].start -= spare;
      }
    }
    out.push({ start: timed[0].start, end: timed[timed.length - 1].end, text: l.text, words: timed });
  }
  return out;
}

export function normWord(w) {
  return String(w).toLowerCase().normalize('NFKD').replace(/[̀-ͯ]/g, '').replace(/[^a-z0-9']/g, '').replace(/'/g, '');
}
