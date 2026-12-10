// Keeps a phone's clock in step with the server's, the way NTP does: ping, note the round trip,
// and trust the samples with the shortest round trips (they had the least time to be delayed).
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else root.ClockSync = factory();
})(typeof self !== 'undefined' ? self : this, function () {
  class ClockSync {
    constructor(opts) {
      this.opts = Object.assign({ keep: 24, best: 5 }, opts || {});
      this.samples = [];
      this.offset = 0; // server time = local time + offset
      this.rtt = Infinity;
      this.locked = false;
    }
    // c0: local send time, s: server time when it answered, c1: local receive time
    add(c0, s, c1) {
      const rtt = c1 - c0;
      if (!(rtt >= 0) || rtt > 5000) return;
      this.samples.push({ rtt, offset: s - (c0 + c1) / 2 });
      if (this.samples.length > this.opts.keep) this.samples.shift();
      const best = this.samples.slice().sort((a, b) => a.rtt - b.rtt).slice(0, this.opts.best);
      const offs = best.map((b) => b.offset).sort((a, b) => a - b);
      this.offset = offs[Math.floor(offs.length / 2)];
      this.rtt = best[0].rtt;
      this.locked = this.samples.length >= 3;
    }
    // A time source with a known offset (for example the PA timecode) can set the clock directly.
    set(offset) { this.offset = offset; this.locked = true; }
    now(local) { return (local == null ? Date.now() : local) + this.offset; }
    // Worst-case error is half the best round trip.
    get error() { return this.rtt / 2; }
  }
  return { ClockSync };
});
