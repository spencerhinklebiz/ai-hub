import test from 'node:test';
import assert from 'node:assert/strict';
import { parseLyrics, timeWords, syllables } from '../js/lyrics.js';
import { buildCards, cardAt, wordAt, chunkPhrase, chunkWords, fontFor, sections, PACKS, FONTS } from '../js/analyze.js';
import { layoutCard } from '../js/layout.js';
import { Player, alignHeard, flattenWords } from '../js/player.js';
import { LiveComposer } from '../js/live.js';
import { searchLyrics, parseTimecode, librarySave, libraryList } from '../js/sources.js';
import { SONG, ENHANCED } from './fixtures.js';
import fs from 'node:fs';

const lines = () => timeWords(parseLyrics(SONG));

test('parses LRC with meta and drops instrumental markers', () => {
  const p = parseLyrics(SONG);
  assert.equal(p.synced, true);
  assert.equal(p.meta.ti, 'Test Song');
  const l = lines();
  assert.equal(l.length, 10);
  assert.equal(l[0].start, 10);
  // line 3 ends before the [00:21] blank marker... capped by natural length, never past next line
  assert.ok(l[2].end <= 24);
  for (const ln of l) for (let k = 1; k < ln.words.length; k++) assert.ok(ln.words[k].start >= ln.words[k - 1].start - 1e-9);
});

test('enhanced LRC keeps word stamps', () => {
  const l = timeWords(parseLyrics(ENHANCED));
  assert.deepEqual(l[0].words.map((w) => w.start), [5, 6.2, 8]);
  assert.ok(l[0].words[1].end <= 8 + 1e-9);
});

test('plain text gets a steady pace', () => {
  const l = timeWords(parseLyrics('one two three\nfour five six'));
  assert.equal(l.length, 2);
  assert.ok(l[1].start > l[0].end);
});

test('syllables', () => {
  assert.equal(syllables('fire'), 1);
  assert.equal(syllables('burning'), 2);
  assert.ok(syllables('everybody') >= 3);
});

test('phrase chunks are 4-5 words and avoid ending on "the"', () => {
  const ws = 'walking down the empty street tonight under neon lights'.split(' ').map((t, i) => ({ text: t, start: i, end: i + 0.9 }));
  const c = chunkPhrase(ws, 5);
  assert.ok(c.every((x) => x.length <= 5 && x.length >= 2));
  assert.ok(c.every((x) => x[x.length - 1].text !== 'the'));
  assert.equal(c.flat().length, ws.length);
});

test('auto mode mixes full-screen words and phrases', () => {
  const cards = buildCards(lines(), { mode: 'auto' });
  const kinds = new Set(cards.map((c) => c.layout));
  assert.ok(kinds.has('word') && kinds.has('phrase'), [...kinds].join());
  // the repeated chorus line hits as single words
  const chorus = cards.filter((c) => c.chorus);
  assert.ok(chorus.length && chorus.every((c) => c.layout === 'word'));
  assert.ok(cards.filter((c) => c.layout === 'phrase').every((c) => c.words.length <= 5));
  // cards never overlap and stay in order
  for (let i = 1; i < cards.length; i++) assert.ok(cards[i].start >= cards[i - 1].end - 1e-9);
  // every lyric word appears exactly once
  assert.equal(cards.reduce((a, c) => a + c.words.length, 0), lines().reduce((a, l) => a + l.words.length, 0));
});

test('hook word is found and marked', () => {
  const s = sections(lines());
  assert.equal(s.hook, 'hold');
  const cards = buildCards(lines());
  assert.ok(cards.some((c) => c.words.some((w) => w.emph && w.text.toLowerCase().startsWith('hold'))));
});

test('fixed modes', () => {
  const w = buildCards(lines(), { mode: 'word' });
  assert.ok(w.every((c) => c.layout === 'word' && c.words.length <= 2));
  const p = buildCards(lines(), { mode: 'phrase', maxWords: 4 });
  assert.ok(p.every((c) => c.words.length <= 4));
  const l = buildCards(lines(), { mode: 'line' });
  assert.ok(l.every((c) => c.layout === 'line'));
});

test('cardAt / wordAt', () => {
  const cards = buildCards(lines());
  assert.equal(cardAt(cards, 0), -1);
  assert.equal(cardAt(cards, 10.01), 0);
  assert.equal(wordAt(cards[0], cards[0].start), 0);
  assert.equal(cardAt(cards, 22.5), -1, 'blank during the instrumental gap');
});

test('fonts: packs, single, shuffle', () => {
  const names = new Set(FONTS.map((f) => f.name));
  for (const p of Object.values(PACKS)) for (const f of p) assert.ok(names.has(f), f);
  const cards = buildCards(lines());
  const word = cards.find((c) => c.layout === 'word');
  assert.equal(fontFor(word, { fontMode: 'pack', pack: 'Retro' }), 'Monoton');
  assert.equal(fontFor(word, { fontMode: 'single', font: 'Caveat' }), 'Caveat');
  const used = new Set(cards.map((c) => fontFor(c, { fontMode: 'shuffle' })));
  assert.ok(used.size >= 4);
  // stable: same card, same font
  assert.equal(fontFor(cards[3], { fontMode: 'shuffle' }), fontFor(cards[3], { fontMode: 'shuffle' }));
});

test('player follows the clock and steps', () => {
  let now = 0;
  const seen = [];
  const p = new Player({ now: () => now, onCard: (c) => seen.push(c ? c.id : null) });
  p.load(lines());
  p.clock.play();
  now = 10.05; p.tick();
  assert.equal(seen.at(-1), 0);
  p.next(); assert.equal(seen.at(-1), 1);
  p.prev(); assert.equal(seen.at(-1), 0);
  now = 30; p.tapLine();
  assert.ok(p.time >= 31.5 - 0.01 && p.time < 31.6, String(p.time));
});

test('heard words lock onto the right place, even in a repeated chorus', () => {
  const l = lines();
  const flat = flattenWords(l);
  const heard = 'we were burning through the night like'.split(' ');
  const r = alignHeard(heard, flat);
  assert.ok(r);
  assert.equal(flat[r.index].n, 'like');
  // misheard words still match
  const r2 = alignHeard('walking down the empty streak tonight'.split(' '), flat);
  assert.equal(flat[r2.index].n, 'tonight');
  // repeated chorus: prefer the one near where we are
  const hold = 'hold on hold on dont let go'.split(' ');
  const near = flat.findIndex((w, i) => i > 40 && w.n === 'hold');
  const r3 = alignHeard(hold, flat, near);
  assert.ok(Math.abs(r3.index - near) < 10, `${r3.index} vs ${near}`);
  assert.equal(alignHeard(['xyzzy', 'plugh', 'foo'], flat), null);
});

test('live mode builds cards from recognised words', () => {
  let now = 0;
  const cards = [];
  const live = new LiveComposer({ now: () => now, onCard: (c, t, grown) => { if (c && !grown) cards.push(c); }, onWord: () => {} });
  live.update('we are the', false); now = 0.3;
  live.update('we are the champions of', false);
  live.update('we are the champions of the world', true);
  assert.ok(cards.some((c) => c.layout === 'word' && c.words[0].text === 'champions'));
  assert.equal(cards.reduce((a, c) => a + c.words.length, 0), 7);
  now = 5; live.tick(); assert.equal(live.card, null);
});

test('layout: one word fills, phrases wrap', () => {
  const measure = (t) => t.length * 0.5;
  const one = layoutCard(['FIRE'], 'word', measure, { w: 1000, h: 500 });
  assert.equal(one.lines.length, 1);
  assert.equal(Math.round(one.size), 500); // height-limited: 4 chars*0.5*500 = 1000 wide
  const ph = layoutCard('WE WERE BURNING THROUGH THE'.split(' '), 'phrase', measure, { w: 1000, h: 1000 });
  assert.ok(ph.lines.length > 1);
  for (const ln of ph.lines) assert.ok(ln.w <= 1000 + 1e-6);
});

test('sources: search maps LRCLIB results, synced first', async () => {
  const fetchFn = async () => ({ ok: true, json: async () => [
    { id: 1, trackName: 'A', artistName: 'X', plainLyrics: 'a', syncedLyrics: null, duration: 200 },
    { id: 2, trackName: 'A', artistName: 'X', plainLyrics: 'a', syncedLyrics: '[00:01.00] a', duration: 200 },
    { id: 3, trackName: 'B', artistName: 'Y', instrumental: true },
  ] });
  const r = await searchLyrics('x a', { fetchFn });
  assert.deepEqual(r.map((x) => x.id), [2, 1]);
  assert.equal(parseTimecode('01:23'), 83);
  const mem = { d: {}, getItem(k) { return this.d[k] ?? null; }, setItem(k, v) { this.d[k] = v; } };
  librarySave({ title: 'A', artist: 'X', synced: true, lyrics: 'l' }, mem);
  librarySave({ title: 'A', artist: 'X', synced: true, lyrics: 'l2' }, mem);
  assert.equal(libraryList(mem).length, 1);
});

test('shared layout cases match (same file the bridge and plugin test against)', () => {
  const cases = JSON.parse(fs.readFileSync(new URL('../../shared/layout_cases.json', import.meta.url)));
  for (const c of cases) {
    const measure = (t) => [...t].reduce((a, ch) => a + (c.advances[ch] ?? c.advances.default), 0);
    const r = layoutCard(c.words, c.layout, measure, c.box, { scale: c.scale ?? 1 });
    assert.deepEqual(r.lines.map((l) => l.words.map((w) => w.i)), c.expect.lines, c.name);
    assert.ok(Math.abs(r.size - c.expect.size) < 1e-3, `${c.name}: ${r.size} vs ${c.expect.size}`);
  }
});

test('function words stick to the right neighbour', () => {
  const mk = (s) => s.split(' ').map((t, i) => ({ text: t, start: i * 0.5, end: i * 0.5 + 0.45 }));
  
  const show = (s) => chunkWords(mk(s)).map((c) => c.map((w) => w.text).join(' '));
  assert.deepEqual(show('Hold on, hold on'), ['Hold on,', 'hold on']);
  assert.deepEqual(show('in the dark'), ['in the dark']);
});
