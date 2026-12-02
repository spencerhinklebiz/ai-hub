// Song clock, card playback and auto-sync from heard words.
import { buildCards, cardAt, wordAt } from './analyze.js';
import { normWord } from './lyrics.js';
import { cleanCards } from './clean.js';

export class Clock {
  constructor(now = () => performance.now() / 1000) {
    this.now = now;
    this.playing = false;
    this.base = 0; // song time when last started/seeked
    this.t0 = 0; // wall time at that moment
  }
  get time() { return this.playing ? this.base + (this.now() - this.t0) : this.base; }
  play() { if (!this.playing) { this.t0 = this.now(); this.playing = true; } }
  pause() { if (this.playing) { this.base = this.time; this.playing = false; } }
  seek(t) { this.base = Math.max(0, t); this.t0 = this.now(); }
  nudge(d) { this.seek(this.time + d); }
}

export class Player {
  constructor({ onCard = () => {}, onWord = () => {}, now } = {}) {
    this.clock = new Clock(now);
    this.onCard = onCard;
    this.onWord = onWord;
    this.lines = [];
    this.cards = [];
    this.mode = 'auto';
    this.maxWords = 5;
    this.clean = 'off';
    this.cur = -1;
    this.word = -1;
  }
  load(lines) {
    this.lines = lines;
    this.rebuild();
  }
  rebuild() {
    this.cards = cleanCards(buildCards(this.lines, { mode: this.mode, maxWords: this.maxWords }), this.clean);
    this.cur = -2; // force a card event on next tick
    this.word = -2;
  }
  setMode(mode, maxWords) {
    this.mode = mode;
    if (maxWords) this.maxWords = maxWords;
    this.rebuild();
  }
  setClean(mode) {
    this.clean = mode;
    this.rebuild();
  }
  /** True once the last card has gone by (the song is over, or nearly). */
  get finished() { return this.cards.length > 0 && this.clock.time > this.cards[this.cards.length - 1].end + 2; }
  get time() { return this.clock.time; }
  tick() {
    const t = this.clock.time;
    const i = cardAt(this.cards, t);
    if (i !== this.cur) {
      this.cur = i;
      this.word = -2;
      this.onCard(i >= 0 ? this.cards[i] : null, t);
    }
    if (i >= 0) {
      const w = wordAt(this.cards[i], t);
      if (w !== this.word) { this.word = w; this.onWord(w, t); }
    }
  }
  /** Jump so card k starts now. */
  goCard(k) {
    if (!this.cards.length) return;
    k = Math.max(0, Math.min(this.cards.length - 1, k));
    this.clock.seek(this.cards[k].start + 0.001);
    this.tick();
  }
  next() {
    const t = this.clock.time;
    const k = this.cards.findIndex((c) => c.start > t + 0.01);
    if (k >= 0) this.goCard(k);
  }
  prev() {
    const t = this.clock.time;
    let k = cardAt(this.cards, t);
    if (k < 0) k = this.cards.findIndex((c) => c.start > t) - 1;
    else if (t - this.cards[k].start < 0.6) k -= 1; // double-tap goes further back
    this.goCard(Math.max(0, k));
  }
  /** "The singer just started the next line": jump to it. */
  tapLine() {
    const t = this.clock.time;
    const k = this.lines.findIndex((l) => l.start > t + 0.15);
    if (k >= 0) this.goLine(k);
    this.clock.play();
  }
  goLine(k) {
    if (!this.lines[k]) return;
    this.clock.seek(this.lines[k].start + 0.001);
    this.tick();
  }
  lineAt(t = this.clock.time) {
    let k = -1;
    this.lines.forEach((l, i) => { if (l.start <= t) k = i; });
    return k;
  }
}

// ------------------------------------------------------------ auto-sync from speech

function lev1(a, b) {
  // true if edit distance <= 1 (cheap check good enough for sung-word mishearing)
  if (a === b) return true;
  if (Math.abs(a.length - b.length) > 1 || Math.min(a.length, b.length) < 3) return false;
  let i = 0;
  let j = 0;
  let edits = 0;
  while (i < a.length && j < b.length) {
    if (a[i] === b[j]) { i++; j++; continue; }
    if (++edits > 1) return false;
    if (a.length > b.length) i++;
    else if (b.length > a.length) j++;
    else { i++; j++; }
  }
  return edits + (a.length - i) + (b.length - j) <= 1;
}

export function flattenWords(lines) {
  const out = [];
  lines.forEach((l, li) => l.words.forEach((w) => out.push({ n: normWord(w.text), start: w.start, end: w.end, line: li })));
  return out;
}

/**
 * Where in the lyrics are the words we just heard?
 * heard: array of normalized words (most recent last). lyr: flattenWords().
 * near: index we think we're at (favoured when the lyrics repeat), or null.
 * Returns {index, score} for the lyric word matching the last heard word, or null.
 */
export function alignHeard(heard, lyr, near = null) {
  const h = heard.filter(Boolean).slice(-8);
  if (h.length < 3) return null;
  const W = h.length + 4;
  let best = null;
  let second = 0;
  for (let j = 0; j < lyr.length; j++) {
    // LCS of h against lyr[j-W+1 .. j], requiring the match to end near j
    const lo = Math.max(0, j - W + 1);
    const seg = lyr.slice(lo, j + 1);
    const dp = Array.from({ length: h.length + 1 }, () => new Array(seg.length + 1).fill(0));
    for (let a = 1; a <= h.length; a++) {
      for (let b = 1; b <= seg.length; b++) {
        dp[a][b] = lev1(h[a - 1], seg[b - 1].n) ? dp[a - 1][b - 1] + 1 : Math.max(dp[a - 1][b], dp[a][b - 1]);
      }
    }
    let score = dp[h.length][seg.length];
    if (!lev1(h[h.length - 1], lyr[j].n) && !(h.length > 1 && lev1(h[h.length - 2], lyr[j].n))) score -= 1;
    if (near !== null) score += Math.max(0, 1 - Math.abs(j - near) / 40) * 0.9; // tie-break toward where we are
    if (!best || score > best.score) { if (best) second = Math.max(second, best.score); best = { index: j, score }; }
    else second = Math.max(second, score);
  }
  if (!best || best.score < 3) return null;
  best.margin = best.score - second;
  return best;
}
