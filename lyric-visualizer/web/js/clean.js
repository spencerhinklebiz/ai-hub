// Clean mode for weddings, corporate and all-ages shows: explicit words are masked or left out.
import { normWord } from './lyrics.js';

// Matched against the word with punctuation and apostrophes removed, lower case.
const PREFIXES = ['fuck', 'motherfuck', 'muthafuck', 'shit', 'bullshit', 'bitch', 'cunt', 'nigg', 'whore', 'slut', 'pussy', 'pussies', 'asshole', 'bastard', 'goddamn', 'dickhead', 'jackass', 'cocksuck'];
const EXACT = new Set(['ass', 'asses', 'dick', 'dicks', 'cock', 'cocks', 'hoe', 'hoes', 'damn', 'fck', 'fk', 'sht', 'btch', 'tits', 'titties', 'fag', 'fags', 'faggot', 'faggots', 'retard', 'retarded']);

export function isExplicit(text) {
  const n = normWord(text);
  if (!n) return false;
  return EXACT.has(n) || PREFIXES.some((p) => n.startsWith(p));
}

/** "Fuckin'," -> "F*****'," : keeps the first letter and the punctuation. */
export function maskWord(text) {
  let first = true;
  return text.replace(/\p{L}/gu, (ch) => { if (first) { first = false; return ch; } return '*'; });
}

/**
 * Apply clean mode to cards. mode: 'off' | 'mask' | 'skip'.
 * 'skip' drops the word; a card left empty is dropped (the screen stays on the previous card or goes blank).
 */
export function cleanCards(cards, mode) {
  if (!mode || mode === 'off') return cards;
  const out = [];
  for (const c of cards) {
    const words = [];
    for (const w of c.words) {
      if (!isExplicit(w.text)) words.push(w);
      else if (mode === 'mask') words.push({ ...w, text: maskWord(w.text) });
    }
    if (words.length) out.push({ ...c, words }); // same id and timing: the card just shows fewer words
  }
  return out;
}
