// Lyric Visualizer: phone/tablet/desktop app.
import { parseLyrics, timeWords, normWord } from './lyrics.js';
import { FONTS, PACKS, fontFor } from './analyze.js';
import { Player, alignHeard, flattenWords } from './player.js';
import { Renderer, DEFAULT_STYLE } from './renderer.js';
import { LiveComposer } from './live.js';
import { BridgeLink } from './link.js';
import { searchLyrics, getLyrics, identifySong, libraryList, librarySave, libraryRemove } from './sources.js';
import { cleanCards } from './clean.js';
import { Setlist } from './setlist.js';

const $ = (id) => document.getElementById(id);
const params = new URLSearchParams(location.search);
const OUTPUT_ONLY = params.has('output');

// ------------------------------------------------------------------ settings
const SETTINGS_KEY = 'lv:settings';
const defaults = {
  ...DEFAULT_STYLE, mode: 'auto', maxWords: 5, mic: false, wake: true,
  bridgeUrl: '', auddToken: '', lang: navigator.language || 'en-US', lag: 0.6, customFonts: [], clean: 'off',
};
const S = { ...defaults, ...JSON.parse(localStorage.getItem(SETTINGS_KEY) || '{}') };
const save = () => localStorage.setItem(SETTINGS_KEY, JSON.stringify(S));
const STYLE_KEYS = Object.keys(DEFAULT_STYLE);
const styleOf = () => Object.fromEntries(STYLE_KEYS.map((k) => [k, S[k]]));
const allFontNames = () => [...FONTS.map((f) => f.name), ...S.customFonts];

// ------------------------------------------------------------------ fonts
async function loadFonts() {
  const jobs = FONTS.map((f) => new FontFace(f.name, `url(fonts/${f.file})`).load().then((ff) => document.fonts.add(ff)).catch(() => {}));
  for (const name of S.customFonts) jobs.push(customFontGet(name).then((buf) => buf && addFontData(name, buf)).catch(() => {}));
  await Promise.all(jobs);
}
async function addFontData(name, buf) {
  const ff = new FontFace(name, buf);
  await ff.load();
  document.fonts.add(ff);
}
function idb() {
  return new Promise((res, rej) => {
    const r = indexedDB.open('lyricviz', 1);
    r.onupgradeneeded = () => r.result.createObjectStore('fonts');
    r.onsuccess = () => res(r.result);
    r.onerror = () => rej(r.error);
  });
}
async function customFontPut(name, buf) {
  const db = await idb();
  await new Promise((res, rej) => { const tx = db.transaction('fonts', 'readwrite'); tx.objectStore('fonts').put(buf, name); tx.oncomplete = res; tx.onerror = () => rej(tx.error); });
}
async function customFontGet(name) {
  const db = await idb();
  return new Promise((res) => { const r = db.transaction('fonts').objectStore('fonts').get(name); r.onsuccess = () => res(r.result); r.onerror = () => res(null); });
}
const b64 = (buf) => { let s = ''; const u = new Uint8Array(buf); for (let i = 0; i < u.length; i += 0x8000) s += String.fromCharCode(...u.subarray(i, i + 0x8000)); return btoa(s); };
const unb64 = (s) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0)).buffer;

// ------------------------------------------------------------------ rendering + outputs
const renderer = new Renderer($('stage'));
renderer.setStyle(styleOf());
let currentCard = null;

const bridge = new BridgeLink({
  role: OUTPUT_ONLY ? 'output' : 'control',
  onStatus: (s, d) => { if ($('bridgeState')) $('bridgeState').textContent = { on: 'connected', connecting: 'connecting…', off: 'not connected', error: `error ${d}` }[s] || s; },
  onCommand: (m) => command(m),
  onMessage: (m) => {
    if (OUTPUT_ONLY) outputMessage(m);
    else if (m.type === 'font' && m.data) addFontData(m.name, unb64(m.data));
    else if (m.type === 'hearing') hearingStatus(m);
    else if (m.type === 'inputs') hearingInputs(m.inputs || []);
    else if (m.type === 'track') trackUpdate(m.track);
    else if (hearOn && ['card', 'word', 'clear'].includes(m.type)) outputMessage(m); // heard words: preview them here
  },
});

let hidden = false;
let currentWord = -1;
function showCard(card) {
  if (card && S.clean !== 'off') card = cleanCards([card], S.clean)[0] || null; // live words aren't pre-cleaned
  currentCard = card;
  currentWord = -1;
  if (!card || hidden) { renderer.showCard(null); bridge.send({ type: 'clear' }); return; }
  const font = fontFor(card, S);
  renderer.showCard(card, font);
  bridge.send({ type: 'card', card: { id: card.id, layout: card.layout, chorus: card.chorus, font, words: card.words.map((w) => ({ text: w.text, emph: !!w.emph })) } });
}
function showWord(i) {
  currentWord = i;
  if (hidden) return;
  renderer.setWord(i);
  bridge.send({ type: 'word', i });
}
/** Blank every output without stopping the song; showing again picks up where the song is. */
function setHidden(h) {
  hidden = h;
  $('btnBlank').classList.toggle('on', hidden);
  $('btnBlank').textContent = hidden ? 'Show' : 'Hide';
  const c = currentCard;
  const w = currentWord;
  showCard(c);
  if (c && w >= 0) showWord(w);
  updateHud();
}
function updateHud() {
  const parts = [];
  if (hidden) parts.push('<b>LYRICS HIDDEN</b>');
  if (S.clean !== 'off') parts.push('clean');
  const nx = setlist.upNext;
  if (player.finished && nx) parts.push(`up next: ${esc(nx.title)}`);
  $('hudInfo').innerHTML = parts.join(' · ');
}
const esc = (t) => String(t).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

function pushStyle() {
  renderer.setStyle(styleOf());
  document.body.classList.toggle('transparent', S.bg === 'transparent');
  bridge.send({ type: 'style', style: styleOf() });
  if (currentCard) showCard(currentCard); // font may have changed
  save();
}

function outputMessage(m) {
  if (m.type === 'card') { renderer.showCard(m.card, m.card.font); }
  else if (m.type === 'word') renderer.setWord(m.i);
  else if (m.type === 'clear') renderer.showCard(null);
  else if (m.type === 'style') { renderer.setStyle(m.style); document.body.classList.toggle('transparent', m.style.bg === 'transparent'); }
  else if (m.type === 'level') renderer.setLevel(m.v);
  else if (m.type === 'font' && m.data) addFontData(m.name, unb64(m.data));
}

// ------------------------------------------------------------------ playback
const player = new Player({ onCard: (c) => { if (!S_live && !hearOn) showCard(c); }, onWord: (i) => { if (!S_live && !hearOn) showWord(i); } });
player.mode = S.mode;
player.maxWords = S.maxWords;
player.clean = S.clean;
const setlist = new Setlist();
let song = null;
let flat = [];
let S_live = false;
const live = new LiveComposer({ onCard: (c) => { if (S_live) showCard(c); }, onWord: (i) => { if (S_live) showWord(i); } });

function loadSong(s, { fromSetlist = false } = {}) {
  song = s;
  if (!fromSetlist) { const k = setlist.items.findIndex((x) => x.title === s.title && x.artist === (s.artist || '')); if (k >= 0) { setlist.index = k; setlist.save(); } }
  const lines = timeWords(parseLyrics(s.lyrics));
  player.load(lines);
  flat = flattenWords(lines);
  player.clock.pause();
  player.clock.seek(0);
  $('songTitle').textContent = `${s.title || 'Lyrics'}${s.artist ? ' — ' + s.artist : ''}${s.synced ? '' : ' (not time-synced: tap to keep time)'}`;
  renderLines();
  librarySave(s);
  renderLibrary();
  renderer.hint = s.synced ? 'Press play when the song starts — or turn on Listen & follow' : 'Press play, then Tap at each new line';
  showCard(null);
  updatePlay();
  if ($('setlist')) renderSetlist();
  updateHud();
}

function renderLines() {
  const el = $('lineList');
  el.innerHTML = '';
  player.lines.forEach((l, i) => {
    const b = document.createElement('button');
    b.innerHTML = `<span class="t">${fmt(l.start)}</span>`;
    b.append(l.text);
    b.onclick = () => { player.goLine(i); player.clock.play(); updatePlay(); };
    el.append(b);
  });
}
let lastLineShown = -2;
function highlightLine() {
  const k = player.lineAt();
  if (k === lastLineShown) return;
  const kids = $('lineList').children;
  if (kids[lastLineShown]) kids[lastLineShown].classList.remove('now');
  if (kids[k]) { kids[k].classList.add('now'); if (!$('panel').classList.contains('hidden')) kids[k].scrollIntoView({ block: 'nearest' }); }
  lastLineShown = k;
}
const fmt = (t) => `${Math.floor(t / 60)}:${(t % 60).toFixed(1).padStart(4, '0')}`;
function updatePlay() { $('btnPlay').textContent = player.clock.playing ? '⏸' : '▶'; }

function setClean(mode) {
  S.clean = mode;
  if (hearOn) sendListen();
  player.setClean(mode);
  syncControls();
  save();
  updateHud();
}
function songStep(dir) {
  const s = dir > 0 ? setlist.next() : setlist.prev();
  if (s) { loadSong(s, { fromSetlist: true }); renderSetlist(); }
}
function renderSetlist() {
  const el = $('setlist');
  el.innerHTML = '';
  $('setCount').textContent = setlist.items.length ? `(${setlist.index + 1 > 0 ? setlist.index + 1 + ' of ' : ''}${setlist.items.length})` : '';
  setlist.items.forEach((s, i) => {
    const row = document.createElement('div');
    row.className = 'set-row' + (i === setlist.index ? ' now' : '');
    const b = document.createElement('button');
    b.className = 'song';
    b.textContent = `${i + 1}. ${s.title}${s.artist ? ' — ' + s.artist : ''}${s.synced ? '' : ' (plain)'}`;
    b.onclick = () => { setlist.go(i); loadSong(s, { fromSetlist: true }); renderSetlist(); };
    row.append(b);
    for (const [label, fn] of [['▲', () => setlist.move(i, -1)], ['▼', () => setlist.move(i, 1)], ['✕', () => setlist.remove(i)]]) {
      const x = document.createElement('button');
      x.className = 'mini';
      x.textContent = label;
      x.onclick = () => { fn(); renderSetlist(); };
      row.append(x);
    }
    el.append(row);
  });
  if (!setlist.items.length) el.innerHTML = '<p class="muted">Load a song and tap “+ Add this song” to build the night’s order. Then “Next song” (or a Resolume button) loads each one.</p>';
}

function command(m) {
  const c = m.cmd;
  if (c === 'next') player.next();
  else if (c === 'prev') player.prev();
  else if (c === 'tap') player.tapLine();
  else if (c === 'play') player.clock.play();
  else if (c === 'pause') player.clock.pause();
  else if (c === 'toggle') player.clock.playing ? player.clock.pause() : player.clock.play();
  else if (c === 'nudge') player.clock.nudge(Number(m.value) || 0);
  else if (c === 'restart') { player.clock.seek(0); player.clock.play(); }
  else if (c === 'hide') setHidden(m.value === undefined || m.value === null ? !hidden : !!Number(m.value));
  else if (c === 'nextSong') songStep(1);
  else if (c === 'prevSong') songStep(-1);
  else if (c === 'clean' && ['off', 'mask', 'skip'].includes(m.value)) setClean(m.value);
  else if (c === 'mode' && ['auto', 'phrase', 'word', 'line'].includes(m.value)) { S.mode = m.value; player.setMode(S.mode, S.maxWords); syncControls(); save(); }
  else if (c === 'font') {
    const names = allFontNames();
    const name = typeof m.value === 'number' ? names[m.value % names.length] : names.find((n) => n.toLowerCase() === String(m.value).toLowerCase());
    if (name) { S.fontMode = 'single'; S.font = name; syncControls(); pushStyle(); }
  } else if (c === 'pack' && PACKS[m.value]) { S.fontMode = 'pack'; S.pack = m.value; syncControls(); pushStyle(); }
  else if (c === 'fontMode' && ['pack', 'single', 'shuffle'].includes(m.value)) { S.fontMode = m.value; syncControls(); pushStyle(); }
  else if (c === 'style' && STYLE_KEYS.includes(m.key)) { S[m.key] = typeof DEFAULT_STYLE[m.key] === 'number' ? Number(m.value) : m.value; syncControls(); pushStyle(); }
  updatePlay();
}

// ------------------------------------------------------------------ listening on this computer (the bridge transcribes)
let hearOn = false;
let hearInputsAsked = false;
let hearHintSet = false;
let hintBefore = '';
function sendListen(on = hearOn) {
  bridge.send({ type: 'listen', on, device: $('hearInput').value || null, mode: S.mode, maxWords: S.maxWords, clean: S.clean });
}
let hearState = {};
function hearingStatus(m) {
  const trackChanged = m.track !== hearState.track || m.mode !== hearState.mode;
  hearState = m;
  $('hearBox').hidden = false;
  if (!tracksLoaded) loadTracks();
  else if (trackChanged) renderTracks();
  if (!hearInputsAsked) { hearInputsAsked = true; bridge.send({ type: 'inputs' }); }
  const wasOn = hearOn;
  hearOn = !!m.on;
  if (hearOn && !wasOn) { if (player.clock.playing) { player.clock.pause(); updatePlay(); } if (S_live) { S_live = false; $('optLive').checked = false; refreshRecognition(); } }
  if (hearOn !== wasOn || !hearHintSet) {
    hearHintSet = true;
    if (hearOn) { hintBefore = renderer.hint; renderer.hint = 'Listening… the words appear here as they’re sung'; }
    else if (wasOn) renderer.hint = hintBefore;
  }
  $('btnHear').classList.toggle('on', hearOn);
  $('btnHear').textContent = hearOn ? '⏹ Stop listening' : '🎤 Listen & show the words';
  const say = {
    off: 'This computer listens to the music and writes down the words as they\'re sung. No lyrics needed.',
    loading: `Loading the speech model${m.model ? ` (${m.model})` : ''}… the first time it downloads it (a minute or two).`,
    ready: 'Ready.', starting: 'Starting…',
    listening: m.mode === 'prepared' ? `Playing: ${m.track} · ${m.sync} · words on the beat`
      : `Listening${m.device ? ` · ${m.device}` : ''} · writing down what it hears${m.busy ? ` · ${m.busy}s per pass` : ''}${m.behind > 0.2 ? ' · computer is struggling to keep up: try a smaller model' : ''}`,
    quiet: `Listening${m.device ? ` · ${m.device}` : ''} · too quiet to hear anything`,
    error: `Problem: ${m.error || 'unknown'}`,
  };
  $('hearState').textContent = say[m.state] || m.state;
  $('hearLevel').style.width = `${Math.min(100, (m.level || 0) * 500)}%`;
  const esc = (t) => String(t).replace(/[&<>]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' }[c]));
  $('hearText').innerHTML = esc(m.heard || '') + (m.pending ? ` <span class="pending">${esc(m.pending)}</span>` : '');
}
// ------------------------------------------------------------------ the DJ's tracks (prepared on the bridge)
const tracks = new Map();
let tracksLoaded = false;
let openTrack = null;
const W = { 'Content-Type': 'application/json', 'X-Lyricviz': '1' };
const escH = (t) => String(t ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
async function loadTracks() {
  try {
    const r = await fetch('api/tracks', { cache: 'no-store' });
    if (!r.ok) return;
    const j = await r.json();
    tracksLoaded = true;
    $('prepBox').hidden = false;
    tracks.clear();
    j.tracks.forEach((t) => tracks.set(t.id, t));
    $('prepLrclib').checked = j.lrclib;
    $('prepMxmState').textContent = j.musixmatch ? 'key saved' : '';
    renderTracks();
  } catch { /* not served by the bridge */ }
}
function trackUpdate(t) { tracks.set(t.id, t); renderTracks(); }
function trackLabel(t) { return [t.artist, t.title].filter(Boolean).join(' – ') || t.file; }
function trackStatus(t) {
  if (t.status === 'ready') {
    const src = t.source === 'transcribed' ? 'words transcribed (no lyrics found)' : `lyrics: ${t.source}${t.synced ? ' (synced)' : ''}`;
    return `ready · ${t.words} words · ${src}${t.matched != null && t.source !== 'transcribed' ? ` · ${Math.round(t.matched * 100)}% heard` : ''}`;
  }
  if (t.status === 'error') return `problem: ${t.error}`;
  return t.status === 'queued' ? 'waiting…' : `${t.step}…`;
}
function renderTracks() {
  const list = [...tracks.values()];
  const ready = list.filter((t) => t.status === 'ready').length;
  const busy = list.filter((t) => t.status === 'queued' || t.status === 'working').length;
  $('prepCount').textContent = list.length ? `· ${ready} ready${busy ? ` · ${busy} preparing` : ''}` : '';
  const playing = hearState.mode === 'prepared' ? hearState.track : '';
  $('trackList').innerHTML = list.map((t) => `<div class="trk${playing && trackLabel(t) === playing ? ' playing' : ''}" data-id="${t.id}">
      <span class="name">${escH(trackLabel(t))}<br><span class="st ${t.status}">${escH(trackStatus(t))}</span></span>
      <button data-act="words" ${t.status === 'ready' ? '' : 'disabled'}>Words</button>
      <button data-act="remove" title="Remove this track">✕</button>
      ${openTrack === t.id ? '<div class="trkedit" id="trkEdit">Loading…</div>' : ''}
    </div>`).join('');
  if (openTrack) fillEditor(openTrack);
}
async function fillEditor(id) {
  const box = $('trkEdit');
  if (!box || box.dataset.filled === id) return;
  box.dataset.filled = id;
  const d = await (await fetch(`api/tracks/${id}`, { cache: 'no-store' })).json();
  box.innerHTML = `<div class="row"><input id="teArtist" placeholder="Artist" value="${escH(d.artist)}"><input id="teTitle" placeholder="Title" value="${escH(d.title)}"></div>
    <p class="muted small">One line per sung line. Fix any wrong words, then Save: they're lined up with the track again.</p>
    <textarea id="teText" spellcheck="false">${escH(d.text)}</textarea>
    <div class="row"><button id="teSave" class="primary">Save words</button><button id="teLookup">Look up lyrics again</button><button id="teClose">Close</button></div>`;
  $('teSave').onclick = () => editTrack(id, { text: $('teText').value, artist: $('teArtist').value, title: $('teTitle').value });
  $('teLookup').onclick = () => editTrack(id, { artist: $('teArtist').value, title: $('teTitle').value, relookup: true });
  $('teClose').onclick = () => { openTrack = null; renderTracks(); };
}
async function editTrack(id, body) {
  const r = await fetch(`api/tracks/${id}`, { method: 'POST', headers: W, body: JSON.stringify(body) });
  if (!r.ok) { alert(await r.text()); return; }
  trackUpdate(await r.json());
  if (body.relookup) { openTrack = null; renderTracks(); } else { const b = $('trkEdit'); if (b) b.dataset.filled = ''; fillEditor(id); }
}
async function uploadFiles(files) {
  const audio = [...files].filter((f) => /\.(mp3|wav|aiff?|flac|m4a|aac|ogg|opus|alac|mp4)$/i.test(f.name));
  if (!audio.length) { $('prepUpload').textContent = 'No audio files there (mp3, wav, aiff, flac, m4a…).'; return; }
  let n = 0;
  for (const f of audio) {
    $('prepUpload').textContent = `Copying ${++n} of ${audio.length}: ${f.name}`;
    const fd = new FormData();
    fd.append('file', f, f.name);
    try {
      const r = await fetch('api/tracks', { method: 'POST', headers: { 'X-Lyricviz': '1' }, body: fd });
      if (r.ok) (await r.json()).added.forEach(trackUpdate);
      else $('prepUpload').textContent = `${f.name}: ${await r.text()}`;
    } catch (e) { $('prepUpload').textContent = `${f.name}: ${e.message}`; }
  }
  $('prepUpload').textContent = `Added ${audio.length} track${audio.length > 1 ? 's' : ''}. They're being prepared (about 1–2 minutes each); you can keep using the app.`;
}
async function filesFromDrop(dt) {
  const out = [];
  const walk = async (entry) => {
    if (entry.isFile) out.push(await new Promise((res, rej) => entry.file(res, rej)));
    else if (entry.isDirectory) {
      const rd = entry.createReader();
      for (;;) {
        const batch = await new Promise((res, rej) => rd.readEntries(res, rej));
        if (!batch.length) break;
        for (const e of batch) await walk(e);
      }
    }
  };
  const entries = [...dt.items].map((i) => i.webkitGetAsEntry && i.webkitGetAsEntry()).filter(Boolean);
  if (entries.length) { for (const e of entries) await walk(e); return out; }
  return [...dt.files];
}
function setupTracks() {
  const dz = $('dropZone');
  ['dragenter', 'dragover'].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.add('over'); }));
  ['dragleave', 'drop'].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.remove('over'); }));
  dz.addEventListener('drop', async (e) => uploadFiles(await filesFromDrop(e.dataTransfer)));
  $('prepFiles').onchange = (e) => { uploadFiles(e.target.files); e.target.value = ''; };
  $('prepFolder').onclick = async () => {
    $('prepUpload').textContent = 'A folder picker opened on this computer (it may be behind the browser)…';
    const r = await fetch('api/tracks/folder', { method: 'POST', headers: W, body: '{}' });
    if (!r.ok) { $('prepUpload').textContent = await r.text(); return; }
    const j = await r.json();
    j.added.forEach(trackUpdate);
    $('prepUpload').textContent = j.cancelled ? '' : `Added ${j.added.length} tracks from ${j.folder}. They're being prepared.`;
  };
  $('trackList').onclick = async (e) => {
    const b = e.target.closest('button[data-act]');
    if (!b) return;
    const id = b.closest('.trk').dataset.id;
    if (b.dataset.act === 'words') { openTrack = openTrack === id ? null : id; renderTracks(); }
    if (b.dataset.act === 'remove' && confirm(`Remove ${trackLabel(tracks.get(id))}?`)) {
      await fetch(`api/tracks/${id}`, { method: 'DELETE', headers: W });
      tracks.delete(id); if (openTrack === id) openTrack = null; renderTracks();
    }
  };
  const saveSrc = async (body) => {
    const r = await fetch('api/tracks/settings', { method: 'POST', headers: W, body: JSON.stringify(body) });
    if (r.ok) { const j = await r.json(); $('prepMxmState').textContent = j.musixmatch ? 'key saved' : 'no key'; }
  };
  $('prepLrclib').onchange = (e) => saveSrc({ lrclib: e.target.checked });
  $('prepMxmSave').onclick = () => { saveSrc({ musixmatch_key: $('prepMxm').value }); $('prepMxm').value = ''; };
}

function hearingInputs(list) {
  const sel = $('hearInput');
  const cur = sel.value || S.hearInput || '';
  sel.innerHTML = '<option value="">System input (microphone)</option>' + list.map((d) => `<option value="${d.name.replace(/"/g, '&quot;')}">${d.name.replace(/</g, '&lt;')}</option>`).join('');
  sel.value = list.some((d) => d.name === cur) ? cur : '';
}

// ------------------------------------------------------------------ listening (auto-sync + live words)
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
let rec = null;
let listenOn = false;
let heard = [];
function startRecognition() {
  if (!SR) { $('listenState').textContent = 'This browser can’t recognise speech (try Chrome or Safari)'; return false; }
  if (rec) return true;
  rec = new SR();
  rec.continuous = true;
  rec.interimResults = true;
  rec.lang = S.lang || 'en-US';
  rec.onresult = (e) => {
    const r = e.results[e.results.length - 1];
    const text = r[0].transcript.trim();
    if (S_live) live.update(text, r.isFinal);
    if (listenOn && flat.length) {
      heard = text.split(/\s+/).map(normWord).filter(Boolean).slice(-8);
      const near = flat.findIndex((w) => w.start >= player.time - 1);
      const m = alignHeard(heard, flat, near >= 0 ? near : null);
      if (m && (m.score >= 4 || (m.score >= 3 && heard.length <= 4))) {
        const target = flat[m.index].end + Number(S.lag);
        const drift = target - player.time;
        if (!player.clock.playing || Math.abs(drift) > 0.5) { player.clock.seek(target); player.clock.play(); updatePlay(); }
        $('listenState').textContent = `Following · line ${flat[m.index].line + 1}${Math.abs(drift) > 0.5 ? ` (moved ${drift > 0 ? '+' : ''}${drift.toFixed(1)}s)` : ''}`;
      } else $('listenState').textContent = `Hearing: “${text.split(/\s+/).slice(-5).join(' ')}”`;
    }
  };
  rec.onerror = (e) => { if (e.error === 'not-allowed') { $('listenState').textContent = 'Microphone not allowed'; stopRecognition(); } };
  rec.onend = () => { if (rec && (listenOn || S_live)) try { rec.start(); } catch { /* already started */ } };
  try { rec.start(); } catch { /* ignore */ }
  return true;
}
function stopRecognition() { const r = rec; rec = null; if (r) { r.onend = null; r.stop(); } }
function refreshRecognition() {
  if (listenOn || S_live) { if (!startRecognition()) { listenOn = false; S_live = false; $('optListen').checked = false; $('optLive').checked = false; } }
  else { stopRecognition(); $('listenState').textContent = ''; }
}

// ------------------------------------------------------------------ mic level for pulse
let analyser = null;
let micStream = null;
async function setMic(on) {
  if (on && !analyser) {
    try {
      micStream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false } });
      const ac = new AudioContext();
      analyser = ac.createAnalyser();
      analyser.fftSize = 1024;
      ac.createMediaStreamSource(micStream).connect(analyser);
    } catch { $('optMic').checked = false; S.mic = false; }
  } else if (!on && micStream) { micStream.getTracks().forEach((t) => t.stop()); micStream = null; analyser = null; }
}
const buf = new Float32Array(1024);
let levelAvg = 0.02;
function micLevel() {
  if (!analyser) return 0;
  analyser.getFloatTimeDomainData(buf);
  let s = 0;
  for (let i = 0; i < buf.length; i++) s += buf[i] * buf[i];
  const rms = Math.sqrt(s / buf.length);
  levelAvg = levelAvg * 0.995 + rms * 0.005; // adapts to how loud the room is
  return Math.max(0, Math.min(1, (rms / (levelAvg * 2.5 + 1e-4)) - 0.4));
}

// ------------------------------------------------------------------ song recognition
async function identify() {
  if (!S.auddToken) { alert('Add your AudD token under Output › Song recognition first.'); switchTab('out'); return; }
  const btn = $('btnIdentify');
  let stream;
  try {
    btn.disabled = true; btn.textContent = 'Listening…';
    stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const mr = new MediaRecorder(stream);
    const chunks = [];
    mr.ondataavailable = (e) => chunks.push(e.data);
    const startedAt = performance.now() / 1000;
    mr.start();
    await new Promise((r) => setTimeout(r, 8000));
    await new Promise((r) => { mr.onstop = r; mr.stop(); });
    btn.textContent = 'Looking it up…';
    const hit = await identifySong(new Blob(chunks, { type: mr.mimeType }), S.auddToken);
    if (!hit) { alert('Couldn’t name that song. Try again closer to the speaker.'); return; }
    const ly = await getLyrics(hit);
    if (!ly) { alert(`It’s ${hit.title} by ${hit.artist}, but no lyrics were found.`); return; }
    loadSong(ly);
    if (ly.synced) { player.clock.seek(hit.offset + (performance.now() / 1000 - startedAt)); player.clock.play(); updatePlay(); }
  } catch (e) { alert(`Song recognition: ${e.message || e}`); }
  finally { if (stream) stream.getTracks().forEach((t) => t.stop()); btn.disabled = false; btn.textContent = 'Name that song'; }
}

// ------------------------------------------------------------------ UI wiring
function switchTab(t) {
  document.querySelectorAll('.tabs button').forEach((b) => b.classList.toggle('on', b.dataset.tab === t));
  document.querySelectorAll('.pane').forEach((p) => p.classList.toggle('on', p.dataset.pane === t));
}
const MODE_HELP = {
  auto: 'Follows the song: fast lines as phrases, choruses and held notes one word at a time.',
  phrase: 'Up to the phrase size at a time, split at natural breaks.',
  word: 'One word at a time, filling the screen.',
  line: 'Each lyric line whole.',
};
const FONT_HELP = {
  pack: 'A pack pairs a big font for single words with one for phrases.',
  single: 'Every word in the font you pick.',
  shuffle: 'A different font for each line. Tap fonts to choose which ones join the shuffle (none chosen = all).',
};
function renderFonts() {
  const grid = $('fontGrid');
  grid.innerHTML = '';
  for (const name of allFontNames()) {
    const b = document.createElement('button');
    b.style.fontFamily = `"${name}"`;
    b.innerHTML = `Lyrics<small>${name}</small>`;
    if (S.fontMode === 'single' && S.font === name) b.classList.add('on');
    if (S.fontMode === 'shuffle' && S.shuffleSet.includes(name)) b.classList.add('on');
    if (S.fontMode === 'pack' && (PACKS[S.pack] || []).includes(name)) b.classList.add('in');
    b.onclick = () => {
      if (S.fontMode === 'shuffle') S.shuffleSet = S.shuffleSet.includes(name) ? S.shuffleSet.filter((n) => n !== name) : [...S.shuffleSet, name];
      else { S.fontMode = 'single'; S.font = name; }
      syncControls(); pushStyle();
    };
    grid.append(b);
  }
  const packs = $('packs');
  packs.innerHTML = '';
  packs.style.display = S.fontMode === 'pack' ? '' : 'none';
  for (const p of Object.keys(PACKS)) {
    const b = document.createElement('button');
    b.textContent = p;
    b.style.fontFamily = `"${PACKS[p][0]}"`;
    b.classList.toggle('on', S.pack === p);
    b.onclick = () => { S.pack = p; syncControls(); pushStyle(); };
    packs.append(b);
  }
}
function syncControls() {
  document.querySelectorAll('#segMode button').forEach((b) => b.classList.toggle('on', b.dataset.v === S.mode));
  document.querySelectorAll('#segFont button').forEach((b) => b.classList.toggle('on', b.dataset.v === S.fontMode));
  document.querySelectorAll('#segClean button').forEach((b) => b.classList.toggle('on', b.dataset.v === S.clean));
  $('modeHelp').textContent = MODE_HELP[S.mode];
  $('fontHelp').textContent = FONT_HELP[S.fontMode];
  for (const [id, k] of [['optCase', 'case'], ['optReveal', 'reveal'], ['optAnim', 'anim'], ['optBg', 'bg'], ['optMotion', 'motion'], ['optColor', 'color'], ['optAccent', 'accent'], ['optSize', 'size'], ['optGlow', 'glow'], ['optPulse', 'pulse'], ['optMax', 'maxWords'], ['optLag', 'lag'], ['auddToken', 'auddToken'], ['optLang', 'lang'], ['bridgeUrl', 'bridgeUrl']]) $(id).value = S[k];
  for (const [id, k] of [['outSize', 'size'], ['outGlow', 'glow'], ['outPulse', 'pulse'], ['outMax', 'maxWords']]) $(id).textContent = S[k];
  $('outLag').textContent = `${S.lag}s`;
  $('optMic').checked = !!S.mic;
  $('optWake').checked = !!S.wake;
  renderFonts();
}
function renderLibrary() {
  const el = $('library');
  el.innerHTML = '';
  libraryList().forEach((s, i) => {
    const b = document.createElement('button');
    b.innerHTML = `<span></span><span class="tag ${s.synced ? 'synced' : ''}">${s.synced ? 'synced' : 'plain'} ✕</span>`;
    b.firstChild.textContent = `${s.title} — ${s.artist || ''}`;
    b.onclick = (e) => { if (e.target.classList.contains('tag')) { libraryRemove(i); renderLibrary(); } else loadSong(s); };
    el.append(b);
  });
  if (!el.children.length) el.innerHTML = '<p class="muted">Songs you load are kept here, so they work offline at the show.</p>';
}

function wire() {
  document.querySelectorAll('.tabs button').forEach((b) => { b.onclick = () => switchTab(b.dataset.tab); });
  const panel = $('panel');
  $('btnPanel').onclick = () => panel.classList.toggle('hidden');
  $('btnHide').onclick = () => panel.classList.add('hidden');
  $('btnPlay').onclick = () => { if (!player.cards.length) return; player.clock.playing ? player.clock.pause() : player.clock.play(); updatePlay(); };
  $('btnNext').onclick = () => player.next();
  $('btnPrev').onclick = () => player.prev();
  $('btnTap').onclick = () => { player.tapLine(); updatePlay(); };
  $('btnBack').onclick = () => player.clock.nudge(-0.25);
  $('btnFwd').onclick = () => player.clock.nudge(0.25);
  $('btnBlank').onclick = () => setHidden(!hidden);
  $('btnSongNext').onclick = () => songStep(1);
  $('btnSongPrev').onclick = () => songStep(-1);
  $('btnSetAdd').onclick = () => { if (song) { setlist.add(song); if (setlist.index < 0) setlist.index = setlist.items.length - 1; setlist.save(); renderSetlist(); } };
  document.querySelectorAll('#segClean button').forEach((b) => { b.onclick = () => setClean(b.dataset.v); });
  $('optListen').onchange = (e) => { listenOn = e.target.checked; refreshRecognition(); };
  $('optLive').onchange = (e) => { S_live = e.target.checked; live.mode = S.mode; showCard(null); refreshRecognition(); };

  $('searchForm').onsubmit = async (e) => {
    e.preventDefault();
    const q = $('q').value.trim();
    if (!q) return;
    const el = $('results');
    el.innerHTML = '<p class="muted">Searching…</p>';
    try {
      const hits = await searchLyrics(q);
      el.innerHTML = hits.length ? '' : '<p class="muted">No lyrics found. Try the artist and title, or paste them below.</p>';
      for (const h of hits) {
        const b = document.createElement('button');
        b.innerHTML = `<span></span><span class="tag ${h.synced ? 'synced' : ''}">${h.synced ? 'synced' : 'plain'} · ${fmt(h.duration || 0).replace(/\.\d$/, '')}</span>`;
        b.firstChild.textContent = `${h.title} — ${h.artist}`;
        b.onclick = () => { loadSong(h); el.innerHTML = ''; };
        el.append(b);
      }
    } catch (err) { el.innerHTML = `<p class="muted">Couldn’t reach the lyrics service (${err.message}). Saved songs still work.</p>`; }
  };
  $('btnIdentify').onclick = identify;
  $('btnPaste').onclick = () => {
    const txt = $('paste').value;
    if (!txt.trim()) return;
    const p = parseLyrics(txt);
    loadSong({ title: $('pasteTitle').value || p.meta.ti || 'Pasted lyrics', artist: p.meta.ar || '', synced: p.synced, lyrics: txt });
  };

  document.querySelectorAll('#segMode button').forEach((b) => { b.onclick = () => { S.mode = b.dataset.v; live.mode = S.mode; player.setMode(S.mode, S.maxWords); syncControls(); save(); if (hearOn) sendListen(); }; });
  document.querySelectorAll('#segFont button').forEach((b) => { b.onclick = () => { S.fontMode = b.dataset.v; syncControls(); pushStyle(); }; });
  const bindStyle = (id, k, num) => { $(id).oninput = (e) => { S[k] = num ? Number(e.target.value) : e.target.value; syncControls(); pushStyle(); }; };
  bindStyle('optCase', 'case'); bindStyle('optReveal', 'reveal'); bindStyle('optAnim', 'anim'); bindStyle('optBg', 'bg'); bindStyle('optMotion', 'motion');
  bindStyle('optColor', 'color'); bindStyle('optAccent', 'accent'); bindStyle('optSize', 'size', true); bindStyle('optGlow', 'glow', true); bindStyle('optPulse', 'pulse', true);
  $('optMax').oninput = (e) => { S.maxWords = Number(e.target.value); live.maxWords = Math.min(S.maxWords, 5); player.setMode(S.mode, S.maxWords); syncControls(); save(); if (hearOn) sendListen(); };
  $('optLag').oninput = (e) => { S.lag = Number(e.target.value); syncControls(); save(); };
  $('optMic').onchange = (e) => { S.mic = e.target.checked; setMic(S.mic); save(); };
  $('optWake').onchange = (e) => { S.wake = e.target.checked; wake(); save(); };
  $('auddToken').onchange = (e) => { S.auddToken = e.target.value.trim(); save(); };
  $('optLang').onchange = (e) => { S.lang = e.target.value.trim() || 'en-US'; save(); if (rec) { stopRecognition(); refreshRecognition(); } };
  $('fontFile').onchange = async (e) => {
    const f = e.target.files[0];
    if (!f) return;
    const name = f.name.replace(/\.[^.]+$/, '').replace(/[-_]+/g, ' ').trim();
    const data = await f.arrayBuffer();
    try { await addFontData(name, data); } catch { alert('That file isn’t a font this device can read.'); return; }
    await customFontPut(name, data);
    if (!S.customFonts.includes(name)) S.customFonts.push(name);
    S.fontMode = 'single'; S.font = name;
    bridge.send({ type: 'font', name, file: f.name, data: b64(data) });
    syncControls(); pushStyle();
  };
  $('btnHear').onclick = () => sendListen(!hearOn);
  setupTracks();
  $('hearInput').onchange = (e) => { S.hearInput = e.target.value; save(); if (hearOn) sendListen(true); };
  $('btnBridge').onclick = () => { S.bridgeUrl = $('bridgeUrl').value.trim(); save(); bridge.connect(S.bridgeUrl); pushStyle(); };
  $('btnFull').onclick = () => { const d = document.documentElement; (d.requestFullscreen || d.webkitRequestFullscreen || (() => {})).call(d); };
  $('btnClean').onclick = () => { document.body.classList.add('clean'); };
  $('stage').onclick = () => { if (document.body.classList.contains('clean')) document.body.classList.remove('clean'); };
  document.addEventListener('keydown', (e) => {
    if (e.target.matches('input, textarea, select')) return;
    if (e.key === ' ') { e.preventDefault(); $('btnPlay').click(); }
    else if (e.key === 'ArrowRight') player.next();
    else if (e.key === 'ArrowLeft') player.prev();
    else if (e.key === 'Enter' || e.key === 't') $('btnTap').click();
    else if (e.key === 'h') document.body.classList.toggle('clean');
    else if (e.key === 'b') setHidden(!hidden);
    else if (e.key === 'n') songStep(1);
    else if (e.key === 'f') $('btnFull').click();
  });
}

let wakeLock = null;
async function wake() {
  try {
    if (S.wake && 'wakeLock' in navigator && !wakeLock) { wakeLock = await navigator.wakeLock.request('screen'); wakeLock.onrelease = () => { wakeLock = null; }; }
    else if (!S.wake && wakeLock) { wakeLock.release(); wakeLock = null; }
  } catch { /* not allowed until a tap */ }
}
document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') wake(); });

// ------------------------------------------------------------------ main loop
let lastLevelSent = 0;
let lastHud = 0;
function frame() {
  if (!OUTPUT_ONLY) {
    if (S_live) live.tick(); else player.tick();
    const lv = micLevel();
    renderer.setLevel(lv);
    const now = performance.now();
    if (analyser && now - lastLevelSent > 66) { bridge.send({ type: 'level', v: Math.round(lv * 100) / 100 }); lastLevelSent = now; }
    $('clock').textContent = fmt(player.time);
    if (now - lastHud > 250) { updateHud(); lastHud = now; }
    highlightLine();
  }
  renderer.draw();
  requestAnimationFrame(frame);
}

async function main() {
  await loadFonts();
  if (OUTPUT_ONLY) {
    document.body.classList.add('output');
    renderer.hint = '';
    bridge.connect(params.get('bridge') || BridgeLink.defaultUrl());
  } else {
    wire();
    syncControls();
    renderLibrary();
    renderSetlist();
    renderer.hint = 'Find a song, paste lyrics, or turn on Live words';
    const url = S.bridgeUrl || (params.has('bridge') ? params.get('bridge') || BridgeLink.defaultUrl() : await bridgeHere());
    if (url) { $('bridgeUrl').value = url; bridge.connect(url); }
    pushStyle();
    if (S.mic) setMic(true);
    document.addEventListener('pointerdown', wake, { once: true });
    const last = libraryList()[0];
    if (last && params.has('resume')) loadSong(last);
  }
  if ('serviceWorker' in navigator && location.protocol !== 'file:') navigator.serviceWorker.register('sw.js').catch(() => {});
  requestAnimationFrame(frame);
}
/** If this page was served by the bridge, connect to it automatically. */
async function bridgeHere() {
  try { const r = await fetch('api/info', { cache: 'no-store' }); if (r.ok && (await r.json()).app === 'lyricviz-bridge') return BridgeLink.defaultUrl(); } catch { /* static hosting */ }
  return '';
}
main();
