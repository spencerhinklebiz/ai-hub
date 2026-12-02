import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { isExplicit, maskWord, cleanCards } from '../js/clean.js';
import { cardMotion, rand01 } from '../js/motion.js';
import { Setlist } from '../js/setlist.js';
import { Player } from '../js/player.js';
import { parseLyrics, timeWords } from '../js/lyrics.js';

test('clean mode finds explicit words without catching innocent ones', () => {
  for (const w of ['fuck', "Fuckin',", 'SHIT!', 'bitches', 'motherfucker', 'damn']) assert.ok(isExplicit(w), w);
  for (const w of ['class', 'assassin', 'Dickens', 'Scunthorpe', 'shiitake', 'hello', 'grass', 'cocktail']) assert.ok(!isExplicit(w), w);
  assert.equal(maskWord("Fuckin',"), "F*****',");
  assert.equal(maskWord('SHIT!'), 'S***!');
});

test('clean mode masks or leaves out, keeping ids and timing', () => {
  const cards = [
    { id: 0, start: 1, end: 2, layout: 'phrase', words: [{ text: 'what', start: 1, end: 1.3 }, { text: 'the', start: 1.3, end: 1.5 }, { text: 'fuck', start: 1.5, end: 2 }] },
    { id: 1, start: 2, end: 3, layout: 'word', words: [{ text: 'SHIT', start: 2, end: 3 }] },
  ];
  assert.equal(cleanCards(cards, 'off'), cards);
  const m = cleanCards(cards, 'mask');
  assert.deepEqual(m.map((c) => c.words.map((w) => w.text)), [['what', 'the', 'f***'], ['S***']]);
  const s = cleanCards(cards, 'skip');
  assert.equal(s.length, 1, 'a card with only an explicit word is dropped');
  assert.deepEqual(s[0].words.map((w) => w.text), ['what', 'the']);
  assert.equal(s[0].id, 0);
  assert.equal(cards[0].words.length, 3, 'input untouched');
});

test('player applies clean mode on rebuild', () => {
  const p = new Player({ now: () => 0 });
  p.load(timeWords(parseLyrics('[00:01.00] oh shit here we go\n[00:04.00] again')));
  assert.ok(p.cards.some((c) => c.words.some((w) => w.text === 'shit')));
  p.setClean('mask');
  assert.ok(p.cards.some((c) => c.words.some((w) => w.text === 's***')));
  p.setClean('skip');
  assert.ok(!p.cards.some((c) => c.words.some((w) => /sh/i.test(w.text))));
});

test('player knows when the song is finished', () => {
  let t = 0;
  const p = new Player({ now: () => t });
  p.load(timeWords(parseLyrics('[00:01.00] one line\n[00:03.00] two line')));
  p.clock.play();
  assert.equal(p.finished, false);
  t = 60;
  assert.equal(p.finished, true);
});

test('kinetic placement is deterministic, stays on screen and matches the shared cases', () => {
  assert.deepEqual(cardMotion(3, 'word', 'center'), { scale: 1, dx: 0, dy: 0, rot: 0 });
  assert.deepEqual(cardMotion(3, 'word', 'kinetic'), cardMotion(3, 'word', 'kinetic'));
  assert.notDeepEqual(cardMotion(3, 'word', 'kinetic'), cardMotion(4, 'word', 'kinetic'));
  for (let id = 0; id < 500; id++) {
    for (const layout of ['word', 'phrase']) {
      const m = cardMotion(id, layout, 'kinetic');
      // the scaled box plus its offset stays inside the original box
      assert.ok(Math.abs(m.dx) + m.scale / 2 <= 0.5 + 1e-9 && Math.abs(m.dy) + m.scale / 2 <= 0.5 + 1e-9);
      assert.ok(Math.abs(m.rot) <= (6 * Math.PI) / 180 + 1e-12);
    }
    const r = rand01(id);
    assert.ok(r >= 0 && r < 1);
  }
  const cases = JSON.parse(fs.readFileSync(new URL('../../shared/motion_cases.json', import.meta.url)));
  for (const c of cases.cards) assert.deepEqual(cardMotion(c.id, c.layout, 'kinetic'), c.expect);
  for (const r of cases.rand) assert.equal(rand01(r.seed), r.r);
});

class MemStore { constructor() { this.m = {}; } getItem(k) { return this.m[k] ?? null; } setItem(k, v) { this.m[k] = v; } }

test('setlist adds, reorders, steps and survives a reload', () => {
  const store = new MemStore();
  const s = new Setlist(store);
  ['A', 'B', 'C'].forEach((t) => s.add({ title: t, lyrics: `[00:01.00] ${t}`, synced: true }));
  assert.equal(s.index, -1);
  assert.equal(s.next().title, 'A');
  assert.equal(s.upNext.title, 'B');
  assert.equal(s.next().title, 'B');
  assert.equal(s.next().title, 'C');
  assert.equal(s.next(), null, 'stays on the last song');
  assert.equal(s.index, 2);
  s.move(2, -1); // C moves up, and stays current
  assert.deepEqual(s.items.map((x) => x.title), ['A', 'C', 'B']);
  assert.equal(s.index, 1);
  s.remove(0);
  assert.equal(s.index, 0);
  assert.equal(s.items[s.index].title, 'C');
  assert.equal(s.prev().title, 'C');
  const again = new Setlist(store);
  assert.deepEqual(again.items.map((x) => x.title), ['C', 'B']);
  assert.equal(again.index, 0);
  assert.equal(again.items[0].lyrics, '[00:01.00] C');
});
