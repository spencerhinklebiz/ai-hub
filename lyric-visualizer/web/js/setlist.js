// The night's songs in order: load the next one with one tap or a Resolume button. Kept on the device.
const KEY = 'lv:setlist';

export class Setlist {
  constructor(store = globalThis.localStorage) {
    this.store = store;
    this.items = [];
    this.index = -1;
    try {
      const s = JSON.parse(store.getItem(KEY) || '{}');
      this.items = Array.isArray(s.items) ? s.items : [];
      this.index = Number.isInteger(s.index) ? Math.min(s.index, this.items.length - 1) : -1;
    } catch { /* start empty */ }
  }
  save() { this.store.setItem(KEY, JSON.stringify({ items: this.items, index: this.index })); }
  add(song) {
    this.items.push({ title: song.title, artist: song.artist || '', synced: !!song.synced, lyrics: song.lyrics });
    this.save();
    return this.items.length - 1;
  }
  remove(i) {
    if (i < 0 || i >= this.items.length) return;
    this.items.splice(i, 1);
    if (this.index > i) this.index -= 1;
    else if (this.index === i) this.index = Math.min(this.index, this.items.length - 1);
    this.save();
  }
  move(i, dir) {
    const j = i + dir;
    if (i < 0 || j < 0 || i >= this.items.length || j >= this.items.length) return;
    [this.items[i], this.items[j]] = [this.items[j], this.items[i]];
    if (this.index === i) this.index = j;
    else if (this.index === j) this.index = i;
    this.save();
  }
  go(i) {
    if (i < 0 || i >= this.items.length) return null;
    this.index = i;
    this.save();
    return this.items[i];
  }
  next() { return this.go(this.index + 1); }
  prev() { return this.go(Math.max(0, this.index - 1)); }
  get upNext() { return this.items[this.index + 1] || null; }
  clear() { this.items = []; this.index = -1; this.save(); }
}
