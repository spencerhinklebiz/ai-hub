// Live mode: no lyrics loaded, show the words as they're recognised.
import { STOP } from './analyze.js';
import { normWord } from './lyrics.js';

export class LiveComposer {
  constructor({ onCard, onWord, now = () => performance.now() / 1000 } = {}) {
    this.onCard = onCard;
    this.onWord = onWord;
    this.now = now;
    this.mode = 'auto';
    this.maxWords = 4;
    this.used = 0; // words of the current utterance already shown
    this.card = null;
    this.lastWordAt = 0;
    this.id = 100000;
  }
  /** transcript: the whole current utterance so far; final: the utterance ended. */
  update(transcript, final = false) {
    const words = transcript.split(/\s+/).filter(Boolean);
    const t = this.now();
    for (let k = this.used; k < words.length; k++) this.addWord(words[k], t);
    this.used = final ? 0 : Math.max(this.used, words.length);
  }
  addWord(text, t) {
    const n = normWord(text);
    const pause = t - this.lastWordAt > 0.8;
    this.lastWordAt = t;
    const big = this.mode === 'word' || (this.mode === 'auto' && n.length >= 6 && !STOP.has(n));
    const full = !this.card || this.card.layout === 'word' || this.card.words.length >= this.maxWords;
    if (big || full || pause || this.mode === 'word') {
      const stopLead = this.mode !== 'word' && STOP.has(n) && !big;
      this.card = { id: this.id++, layout: big ? 'word' : stopLead ? 'phrase' : this.mode === 'line' ? 'line' : 'phrase', words: [], chorus: false, line: this.id };
      this.card.words.push({ text, start: t, end: t + 0.3, emph: big && n.length >= 7 });
      this.onCard(this.card, t);
      this.onWord(0, t);
      return;
    }
    this.card.words.push({ text, start: t, end: t + 0.3, emph: false });
    this.onCard(this.card, t, true); // same card, grown
    this.onWord(this.card.words.length - 1, t);
  }
  /** Clear the screen after a silence. */
  tick() {
    if (this.card && this.now() - this.lastWordAt > 2.5) { this.card = null; this.onCard(null, this.now()); }
  }
}
