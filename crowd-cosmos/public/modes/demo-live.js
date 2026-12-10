/* global CC */
// For previews with no server: a pretend light desk and a pretend crowd sending words.
CC.startDemoLive = function (env, getState) {
  const L = env.live;
  const cues = [
    { fx: 'wave', color: '#8be9ff', color2: '#05060d', dir: 'fb', period: 2.5, label: 'Wave to the back' },
    { fx: 'ring', color: '#b05bff', color2: '#05060d', speed: 0.5, label: 'Rings from the stage' },
    { fx: 'text', text: 'HELLO LA', color: '#ffd23f', style: 'scroll', speed: 7, view: 14, label: 'Text: HELLO LA' },
    { fx: 'chase', colors: ['#ff5fa2', '#8be9ff', '#ffd23f'], bpm: 124, bands: 6, label: 'Chase' },
    { fx: 'vote', colors: ['#ff5f6d', '#4a9bff'], color: '#ffffff', label: 'Vote' },
    { fx: 'rainbow', speed: 0.2, label: 'Rainbow' },
    { fx: 'sparkle', color: '#ffffff', rate: 5, density: 0.2, label: 'Sparkle' },
    { fx: 'lighter', color: '#ff9a3c', label: 'Lighters up' },
  ];
  let i = 0, voteTimer = null;
  function next() {
    const c = Object.assign({ t0: Date.now(), fade: 800 }, cues[i % cues.length]);
    L.prev = L.cue; L.cue = c; i++;
    if (c.fx === 'vote') startVote(); else if (L.vote) endVote();
    if (i % cues.length === 3) golden();
    if (i % cues.length === 6) duets();
  }
  // Votes in the demo: pretend phones pick red or blue over a few seconds.
  const choice = new Map();
  function startVote() {
    choice.clear();
    L.vote = { question: 'Red or blue for the drop?', options: [{ label: 'Red', color: '#ff5f6d' }, { label: 'Blue', color: '#4a9bff' }], endsAt: Date.now() + 9000 };
    voteTimer = setInterval(() => {
      const s = getState();
      for (const st of s.stars) if (!choice.has(st.id) && Math.random() < 0.15) choice.set(st.id, st.x + Math.random() * 0.6 > 0.75 ? 1 : 0);
      L.tally = [0, 0];
      for (const v of choice.values()) L.tally[v]++;
    }, 300);
  }
  function endVote() {
    clearInterval(voteTimer);
    const counts = L.tally || [0, 0];
    L.voteEnd = { at: Date.now(), counts, winner: counts[1] >= counts[0] ? 1 : 0, options: L.vote.options };
    L.vote = null;
  }
  function golden() {
    const s = getState();
    const st = s.stars[Math.floor(Math.random() * s.stars.length)];
    if (st) L.golden = { at: Date.now(), pos: { x: st.x, y: st.y }, zone: st.y < 0.5 ? 'Front' : 'Back' };
  }
  function duets() {
    const s = getState();
    if (s.stars.length < 6) return;
    const pick = () => s.stars[Math.floor(Math.random() * s.stars.length)];
    L.duets = ['#ff5fa2', '#8be9ff', '#5fe08a'].map((color, k) => ({ a: pick(), b: pick(), color, mark: ['◆●', '▲★', '☾♪'][k], done: false }));
    setTimeout(() => { if (L.duets[0]) L.duets[0].done = true; }, 6000);
    setTimeout(() => { if (L.duets[2]) L.duets[2].done = true; }, 11000);
    setTimeout(() => { L.duets = []; }, 20000);
  }
  // Votes show on the pretend phones too.
  env.decorateState = (s) => { if (L.vote) for (const st of s.stars) if (choice.has(st.id)) st.v = choice.get(st.id); return s; };
  next();
  setInterval(next, +(env.params.get('cueMs') || 9000));

  // Words: a pretend crowd sends messages.
  const lines = ['we love the moon', 'hello from the back', 'turn it up', 'stars tonight', 'happy birthday maya', 'dance', 'more bass', 'this is magic', 'love from portland', 'fire', 'cosmos', 'one more song', 'sun is coming up', 'so happy right now', 'moon moon moon', 'calm ocean waves'];
  const counts = new Map();
  const colorOf = (w) => ({ love: '#ff5fa2', fire: '#ff6a2b', moon: '#8be9ff', stars: '#8be9ff', cosmos: '#8be9ff', dance: '#b05bff', bass: '#b05bff', happy: '#ffd23f', sun: '#ffd23f', magic: '#b48cff', ocean: '#4a9bff', calm: '#4a9bff' }[w]);
  const stop = new Set(['the', 'from', 'it', 'up', 'is', 'this', 'so', 'one', 'we', 'right', 'now', 'more']);
  let j = 0;
  function say() {
    const text = lines[j++ % lines.length];
    const words = text.split(' ');
    const color = words.map(colorOf).find(Boolean) || '#cfd8ff';
    for (const w of words) if (!stop.has(w)) { counts.set(w, (counts.get(w) || 0) + 1); if (!L.wordColors.has(w)) L.wordColors.set(w, colorOf(w) || color); }
    L.words = [...counts.entries()].sort((a, b) => b[1] - a[1]).slice(0, 50);
    L.newTexts.push({ text, color });
    if (j % 4 === 0) L.cards.push({ text, color });
  }
  for (let k = 0; k < 10; k++) say();
  L.newTexts.length = 0;
  setInterval(say, 3500);
};
