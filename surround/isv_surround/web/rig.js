// Rig math for the page. Mirrors isv_surround/rig.py compute_alignment so a
// rig can be planned with no engine running. tests/test_rig_js.py keeps them equal.
(function (root) {
  function dist(a, b) {
    let s = 0;
    for (let i = 0; i < 3; i++) s += (Number(a[i] || 0) - Number(b[i] || 0)) ** 2;
    return Math.sqrt(s);
  }
  function mainCenter(layout) {
    const m = layout.speakers.filter((s) => s.role === "main").map((s) => s.pos);
    if (!m.length) return [0, 0, 2];
    return [0, 1, 2].map((i) => m.reduce((a, p) => a + Number(p[i] || 0), 0) / m.length);
  }
  function round(v, d) { const k = 10 ** d; return Math.round(v * k) / k; }
  function computeAlignment(layout) {
    const c = Number(layout.speed_of_sound ?? 343);
    const prec = Number(layout.precedence_ms ?? 10);
    const ref = layout.reference || [0, 0, 1.7];
    const mode = layout.align_mode || "tower";
    const mc = mainCenter(layout);
    const mains = layout.speakers.filter((s) => s.role === "main");
    const dMainRef = mains.length ? mains.reduce((a, s) => a + dist(s.pos, ref), 0) / mains.length : dist(mc, ref);
    const out = {};
    for (const s of layout.speakers) {
      const dRef = dist(s.pos, ref);
      let delay, gain, note = "";
      if (s.role === "main") { delay = 0; gain = 0; }
      else if (s.role === "sub") {
        delay = Math.max(0, (dMainRef - dRef) / c * 1000);
        gain = 0;
        if ((dRef - dMainRef) / c * 1000 > 2) note = "Sub is farther than the mains: move it forward or delay the mains by hand.";
      } else {
        if (mode === "reference") delay = Math.max(0, (dMainRef - dRef) / c * 1000 + prec);
        else delay = dist(mc, s.pos) / c * 1000 + prec;
        if (s.role === "far") gain = Number(layout.far_level_db ?? 0);
        else {
          const comp = 20 * Math.log10(Math.max(dRef, 0.5) / Math.max(dMainRef, 0.5));
          gain = Number(layout.ring_level_db ?? -4) + Math.max(-6, Math.min(6, comp));
        }
      }
      delay += Number(s.delay_trim_ms || 0);
      gain += Number(s.gain_trim_db || 0);
      out[s.id] = { delay_ms: round(delay, 3), gain_db: round(gain, 2), note };
    }
    return out;
  }
  const api = { computeAlignment, mainCenter, dist };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.Rig = api;
})(typeof window !== "undefined" ? window : globalThis);
