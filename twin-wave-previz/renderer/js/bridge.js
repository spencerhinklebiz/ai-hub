// The app talks to the main process through window.previz (set by main/preload.js).
// Outside Electron (a plain browser, used for headless tests) a stand-in keeps the page working:
// settings go to localStorage, files download, and DMX can be injected with window.__injectDmx().

export function getBridge() {
  if (window.previz) return window.previz;
  const dmxHandlers = [];
  const recFiles = new Map();
  window.__injectDmx = (universes) => dmxHandlers.forEach((h) => h(universes));
  const download = (name, blob) => {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
    return name;
  };
  const pick = () => new Promise((resolve) => {
    const i = document.createElement('input');
    i.type = 'file';
    i.accept = '.json,application/json';
    i.onchange = async () => resolve(i.files[0] ? { path: i.files[0].name, text: await i.files[0].text() } : null);
    i.click();
  });
  return {
    isElectron: false,
    appInfo: async () => ({ version: 'browser', platform: navigator.platform }),
    getSettings: async () => JSON.parse(localStorage.getItem('twp-settings') || '{}'),
    setSettings: async (s) => localStorage.setItem('twp-settings', JSON.stringify(s)),
    readBundled: async (name) => { const r = await fetch(`../data/${name}`); return r.ok ? r.text() : null; },
    readFile: async () => ({ ok: false, error: 'Not available in a browser.' }),
    openJSON: pick,
    openFile: () => new Promise((resolve) => {
      const i = document.createElement('input');
      i.type = 'file';
      i.onchange = async () => resolve(i.files[0] ? { path: i.files[0].name, name: i.files[0].name, data: new Uint8Array(await i.files[0].arrayBuffer()) } : null);
      i.click();
    }),
    readBinary: async () => ({ error: 'Not available in a browser.' }),
    saveText: async (_t, name, text) => download(name, new Blob([text], { type: 'application/json' })),
    htmlToPdf: async () => null, // a PDF needs the desktop app
    saveBinary: async (_t, name, data) => download(name, new Blob([data])),
    saveFilesToFolder: async (_t, files) => { files.forEach((f) => download(f.name, new Blob([f.data]))); return 'Downloads'; },
    dmxConfig: async () => ({ artnet: false, sacn: false, universes: [], errors: ['DMX input needs the desktop app.'], addresses: [] }),
    dmxJoin: async () => null,
    onDmx: (fn) => dmxHandlers.push(fn),
    onDmxStatus: () => {},
    onMenu: () => {},
    // recording in a browser: chunks are held in memory and downloaded at the end
    askMicrophone: async () => true,
    defaultRecordFolder: async () => 'Downloads',
    chooseFolder: async () => 'Downloads',
    showInFolder: async () => {},
    recOpen: async (_folder, name) => { recFiles.set(name, []); return name; },
    recWrite: async (id, data) => { recFiles.get(id).push(data); },
    recClose: async (id) => { download(id, new Blob(recFiles.get(id))); recFiles.delete(id); },
    updates: { check: async () => null },
    onUpdateStatus: () => {},
    syphon: {
      hasSharedTexture: false,
      status: async () => ({ available: false, error: 'Syphon needs the desktop app on a Mac.', servers: [] }),
      refresh: async () => ({ available: false, servers: [] }),
      connect: async () => ({ ok: false, error: 'Syphon needs the desktop app on a Mac.' }),
      disconnect: async () => true,
      onStatus: () => {},
      onFrame: () => {},
    },
  };
}
