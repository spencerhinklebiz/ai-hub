// Where lyrics come from: LRCLIB (free, time-synced), pasted text, and optional song recognition.

const LRCLIB = 'https://lrclib.net/api';

export async function searchLyrics(q, { fetchFn = fetch } = {}) {
  const r = await fetchFn(`${LRCLIB}/search?q=${encodeURIComponent(q)}`);
  if (!r.ok) throw new Error(`Lyrics search failed (${r.status})`);
  const list = await r.json();
  return list
    .filter((x) => !x.instrumental && (x.syncedLyrics || x.plainLyrics))
    .sort((a, b) => (b.syncedLyrics ? 1 : 0) - (a.syncedLyrics ? 1 : 0))
    .slice(0, 25)
    .map((x) => ({
      id: x.id, title: x.trackName, artist: x.artistName, album: x.albumName, duration: x.duration,
      synced: !!x.syncedLyrics, lyrics: x.syncedLyrics || x.plainLyrics,
    }));
}

export async function getLyrics({ artist, title, album = '', duration = 0 }, { fetchFn = fetch } = {}) {
  const p = new URLSearchParams({ artist_name: artist, track_name: title });
  if (album) p.set('album_name', album);
  if (duration) p.set('duration', String(Math.round(duration)));
  const r = await fetchFn(`${LRCLIB}/get?${p}`);
  if (r.ok) {
    const x = await r.json();
    if (x.syncedLyrics || x.plainLyrics) {
      return { id: x.id, title: x.trackName, artist: x.artistName, synced: !!x.syncedLyrics, lyrics: x.syncedLyrics || x.plainLyrics, duration: x.duration };
    }
  }
  const hits = await searchLyrics(`${artist} ${title}`, { fetchFn });
  return hits[0] || null;
}

/** "01:23" or "1:02:03" -> seconds */
export function parseTimecode(tc) {
  if (!tc) return 0;
  return String(tc).split(':').map(Number).reduce((a, b) => a * 60 + b, 0);
}

/**
 * Name the song playing from a short recording (AudD service; needs the owner's token).
 * Returns {artist, title, album, offset} where offset is the song position at the start of the clip.
 */
export async function identifySong(blob, token, { fetchFn = fetch } = {}) {
  const fd = new FormData();
  fd.append('api_token', token);
  fd.append('file', blob, 'clip.webm');
  const r = await fetchFn('https://api.audd.io/', { method: 'POST', body: fd });
  const j = await r.json();
  if (j.status !== 'success') throw new Error(j.error?.error_message || 'Song recognition failed');
  if (!j.result) return null;
  return { artist: j.result.artist, title: j.result.title, album: j.result.album || '', offset: parseTimecode(j.result.timecode) };
}

// ---- small local library so a set works offline once songs are loaded

const KEY = 'lv:library';
export function libraryList(store = globalThis.localStorage) {
  try { return JSON.parse(store.getItem(KEY) || '[]'); } catch { return []; }
}
export function librarySave(song, store = globalThis.localStorage) {
  const list = libraryList(store).filter((s) => !(s.title === song.title && s.artist === song.artist));
  list.unshift({ title: song.title, artist: song.artist, synced: song.synced, lyrics: song.lyrics, savedAt: Date.now() });
  store.setItem(KEY, JSON.stringify(list.slice(0, 200)));
}
export function libraryRemove(i, store = globalThis.localStorage) {
  const list = libraryList(store);
  list.splice(i, 1);
  store.setItem(KEY, JSON.stringify(list));
}
