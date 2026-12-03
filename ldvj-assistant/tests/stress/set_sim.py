"""Stress test: a long DJ set through the live path, scored against the known truth.

  python tests/stress/set_sim.py [--minutes 20] [--sr 44100] [--noise 0.02] [--gain 1.0]

Builds a set of songs (different styles, keys, tempos), joined by beatmatched blends and by
silences, plays it through LiveAnalyzer + Director in simulated real time, and reports:
speed (x real time), beat-grid error over time, section accuracy per bar, drops caught on the
beat, song changes, and anything that grew without bound.
"""
from __future__ import annotations

import argparse
import math
import sys
import time
import tracemalloc
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from ldvj.analysis import LiveAnalyzer  # noqa: E402
from ldvj.clock import BeatClock  # noqa: E402
from ldvj.director import Director  # noqa: E402
from ldvj.profile import load_profile  # noqa: E402
from ldvj.synth import make_track  # noqa: E402

SONG_LAYOUTS = [
    (("intro", 8), ("groove", 16), ("breakdown", 8), ("build", 8), ("drop", 16), ("groove", 8), ("outro", 8)),
    (("groove", 16), ("breakdown", 16), ("build", 8), ("drop", 16), ("groove", 16)),
    (("intro", 16), ("build", 8), ("drop", 16), ("breakdown", 8), ("build", 8), ("drop", 16)),
    (("groove_fill", 24), ("breakdown", 8), ("hit", 8), ("build", 8), ("drop", 16), ("groove", 8)),
]


def build_set(minutes: float, sr: int, seed: int = 3, bpm: float = 126.0, blends: bool = True):
    """Returns audio, a truth timeline (t_start, bar_len, section, song) and drop times.
    Every third song follows a 4 s silence; the others are beatmatched 16-bar blends: the new
    song starts (in the truth) where the blend begins, and the old one fades out under it."""
    rng = np.random.default_rng(seed)
    bar_len = 4 * 60 / bpm
    audio = np.zeros(0, dtype=np.float32)
    truth, drops, switches = [], [], []
    song = 0
    while len(audio) / sr < minutes * 60:
        layout = SONG_LAYOUTS[song % len(SONG_LAYOUTS)]
        y, _, info = make_track(bpm=bpm, sr=sr, offset=0.0, layout=layout, seed=int(rng.integers(1000)),
                                key_shift=int(rng.integers(-5, 6)), style="a" if song % 2 == 0 else "b")
        n_bars = sum(n for _, n in layout)
        y = y[: int(round(n_bars * bar_len * sr))]
        gap = song > 0 and song % 3 == 0
        blend = blends and song > 0 and not gap
        if gap:
            t_sil = len(audio) / sr
            audio = np.concatenate([audio, np.zeros(int(4 * sr), dtype=np.float32)])
            truth.append((t_sil, 4.0, "waiting", -1))
        if blend:
            fade = min(int(round(16 * bar_len * sr)), len(audio), len(y))
            start = len(audio) - fade
            g = np.linspace(0, 1, fade, dtype=np.float32)
            audio[start:] = audio[start:] * (1 - g) + y[:fade] * g
            audio = np.concatenate([audio, y[fade:]])
            t0 = start / sr
            truth[:] = [x for x in truth if x[0] < t0]      # the old song's tail belongs to the blend
            switches.append(t0)
        else:
            t0 = len(audio) / sr
            audio = np.concatenate([audio, y])
        b = 0
        for name, n in layout:
            sec = {"groove_fill": "groove", "hit": "breakdown", "outro": "end"}.get(name, name)
            for k in range(n):
                truth.append((t0 + (b + k) * bar_len, bar_len, sec, song))
            if name == "drop":
                drops.append(t0 + b * bar_len)
            b += n
        song += 1
    build_set.switches = switches
    return audio, truth, drops


def section_at(truth, t):
    lo, hi = 0, len(truth) - 1
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if truth[mid][0] <= t:
            lo = mid
        else:
            hi = mid - 1
    return truth[lo]


def run(minutes=20.0, sr=44100, noise=0.0, gain=1.0, bpm=126.0, verbose=True):
    audio, truth, drops = build_set(minutes, sr, bpm=bpm)
    rng = np.random.default_rng(9)
    if noise:
        audio = audio + noise * rng.standard_normal(len(audio)).astype(np.float32)
    audio = (audio * gain).astype(np.float32)
    prof = load_profile(ROOT / "profiles" / "default.yaml")
    clock = BeatClock(120, anchor=0.0)
    la = LiveAnalyzer(sr, clock)
    d = Director(prof, clock, "headliner")
    d.start_set(0, minutes)
    tracemalloc.start()
    t0 = time.perf_counter()
    last = None
    phase_err = []
    phase_settled = []
    bad_times = []
    misses = []
    sec_hits = sec_total = 0
    fired_drops = []
    errors = 0
    acts_n = 0
    max_accents = 0
    events = []
    block = 512
    for i in range(0, len(audio), block):
        ts = i / sr
        now = ts + block / sr + 0.03
        try:
            for e in la.feed(audio[i:i + block], ts):
                events.append((now, e))
                if e[0] == "section":
                    acts_n += len(d.on_section(e[1], e[2], clock.position_at(now), la.structure.state, now))
                elif e[0] == "drop":
                    for a in d.on_drop_detected(e[1], la.structure.state, now):
                        acts_n += 1
                        if a.why.startswith("drop"):
                            fired_drops.append(clock.time_of_beat(a.beat))
                elif e[0] == "song_change":
                    d.on_song_change()
            b = math.floor(clock.beat_at(now))
            if last is None:
                last = b
            for bb in range(last + 1, b + 1):
                for a in d.on_beat(clock.position(bb), la.structure.state, now):
                    acts_n += 1
                    if a.kind == "on" and a.why.startswith("drop on the beat"):
                        fired_drops.append(clock.time_of_beat(a.beat))
                max_accents = max(max_accents, len(d.accents))
            last = max(last, b)
        except Exception:   # the show must go on: count, keep going
            errors += 1
            if errors < 3:
                import traceback
                traceback.print_exc()
        # score once a second
        if i % sr < block and ts > 5:
            tr = section_at(truth, ts)
            if tr[2] != "waiting" and la.structure.state.song_active:
                # beat grid error: distance from a true beat (true beats every 60/bpm from song start grid)
                period = 60 / bpm
                k = round((ts - tr[0]) / period)
                true_beat_t = tr[0] + k * period
                b_true = clock.beat_at(true_beat_t)
                err_ms = abs(b_true - round(b_true)) * period * 1000
                phase_err.append(err_ms)
                # settled: 12+ s into a song (a new song after a gap needs a moment to lock on)
                starts = [x[0] for x in truth if x[3] == tr[3]]
                if starts and ts - starts[0] > 12:
                    phase_settled.append(err_ms)
                    if err_ms > 60:
                        bad_times.append(round(ts))
            st = la.structure.state.section
            want = tr[2]
            ok = st == want or (want == "drop" and st in ("drop", "groove")) or (want == "end" and st in ("end", "breakdown")) \
                or (want == "intro" and st in ("intro",)) or (want == "groove" and st == "drop")
            sec_total += 1
            sec_hits += ok
            if not ok:
                misses.append((round(ts), want, st))
    elapsed = time.perf_counter() - t0
    cur, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    dur = len(audio) / sr
    caught = sum(1 for dt in drops if any(abs(f - dt) < 0.08 for f in fired_drops))
    pe = np.array(phase_err) if phase_err else np.array([0.0])
    report = {
        "minutes": round(dur / 60, 1), "sr": sr, "noise": noise, "gain": gain, "bpm": bpm,
        "speed_x_realtime": round(dur / elapsed, 1),
        "errors": errors,
        "grid_ms_median": round(float(np.median(pe)), 1), "grid_ms_p95": round(float(np.percentile(pe, 95)), 1),
        "grid_ms_max": round(float(pe.max()), 1),
        "grid_ms_p95_settled": round(float(np.percentile(phase_settled, 95)), 1) if phase_settled else None,
        "grid_off_>60ms_at_s": bad_times[:20],
        "section_misses": misses,
        "section_accuracy": round(sec_hits / max(sec_total, 1), 3),
        "drops_true": len(drops), "drops_on_beat": caught,
        "songs_started_or_changed": sum(1 for _, e in events if e[0] in ("song_start", "song_change")),
        "blends_in_set": len(build_set.switches),
        "song_changes_heard_s": [round(float(e[2])) for _, e in events if e[0] == "song_change"],
        "blend_starts_s": [round(x) for x in build_set.switches],
        "false_drop_cancels": sum(1 for _, e in events if e[0] == "drop_cancel"),
        "max_accents_held": max_accents, "actions": acts_n,
        "mem_peak_mb": round(peak / 1e6, 1),
        "bpm_end": round(clock.bpm, 2),
    }
    if verbose:
        for k, v in report.items():
            print(f"{k:>26}: {v}")
    return report, events, truth


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=20)
    ap.add_argument("--sr", type=int, default=44100)
    ap.add_argument("--noise", type=float, default=0.0)
    ap.add_argument("--gain", type=float, default=1.0)
    ap.add_argument("--bpm", type=float, default=126.0)
    a = ap.parse_args()
    run(a.minutes, a.sr, a.noise, a.gain, a.bpm)
