// Offline cache: the app, its fonts, and the last lyrics searches work without a connection.
const VERSION = 'lv-0.3.0';
const CORE = ['./', 'index.html', 'css/app.css', 'manifest.webmanifest', 'icons/icon-192.png',
  'js/app.js', 'js/analyze.js', 'js/layout.js', 'js/link.js', 'js/live.js', 'js/lyrics.js', 'js/player.js', 'js/renderer.js', 'js/sources.js', 'js/clean.js', 'js/motion.js', 'js/setlist.js',
  ...['Anton', 'BebasNeue', 'ArchivoBlack', 'Bungee', 'RubikMonoOne', 'Monoton', 'Oswald', 'Inter', 'PlayfairDisplay', 'AbrilFatface',
    'Righteous', 'SpaceMono', 'PermanentMarker', 'Caveat', 'Pacifico', 'PressStart2P'].map((f) => `fonts/${f}.ttf`)];
self.addEventListener('install', (e) => { e.waitUntil(caches.open(VERSION).then((c) => c.addAll(CORE)).then(() => self.skipWaiting())); });
self.addEventListener('activate', (e) => {
  e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== VERSION && k !== VERSION + '-data').map((k) => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener('fetch', (e) => {
  const u = new URL(e.request.url);
  if (e.request.method !== 'GET' || u.pathname.endsWith('/ws') || u.pathname.includes('/api/') || u.pathname.includes('/sandbox')) return;  // live streams and the sandbox go straight to the bridge
  if (u.origin !== location.origin) {
    // lyrics lookups: network first, cached copy when offline
    if (u.hostname === 'lrclib.net') e.respondWith(fetch(e.request).then((r) => { const c = r.clone(); caches.open(VERSION + '-data').then((x) => x.put(e.request, c)); return r; }).catch(() => caches.match(e.request)));
    return;
  }
  // app files: network first so updates arrive, cache when offline
  e.respondWith(fetch(e.request).then((r) => { if (r.ok) { const c = r.clone(); caches.open(VERSION).then((x) => x.put(e.request, c)); } return r; })
    .catch(() => caches.match(e.request, { ignoreSearch: true })));
});
