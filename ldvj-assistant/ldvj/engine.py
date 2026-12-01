"""Live engine: audio in -> analysis -> beat scheduler -> director -> MIDI/OSC."""
from __future__ import annotations

import asyncio
import json
import logging
import math
import queue
import threading
import time
from pathlib import Path

from . import __version__
from .analysis import LiveAnalyzer
from .clock import BeatClock, countdown
from .director import Act, Director, Settings
from .link import LinkSync
from .outputs import MidiWatcher, Router, list_midi_ports
from .profile import Profile

log = logging.getLogger("ldvj.engine")
SETTINGS = Path(__file__).resolve().parent.parent / ".ldvj-settings.json"   # kept across updates


def load_settings() -> dict:
    try:
        return json.loads(SETTINGS.read_text())
    except Exception:
        return {}


def save_settings(changes: dict) -> None:
    data = load_settings()
    data.update(changes)
    try:
        SETTINGS.write_text(json.dumps(data, indent=2))
    except Exception as e:
        log.warning("couldn't save settings: %s", e)


class Engine:
    def __init__(self, profile: Profile, mode: str = "headliner", dry_run: bool = False,
                 link_mode: str = "off", set_minutes: float = 60.0, center_bpm: float = 128.0,
                 audio_device=None, demo: str | None = None, meter: str | int | None = None):
        self.profile = profile
        self.lock = threading.RLock()
        self.clock = BeatClock(bpm=center_bpm, anchor=time.monotonic(), phrase_bars=profile.phrase_bars)
        self.director = Director(profile, self.clock, mode=mode, settings=Settings(set_minutes=set_minutes))
        self.router = Router(profile, dry_run=dry_run)
        self.link = LinkSync(link_mode)
        self.center_bpm = center_bpm
        m = meter if meter is not None else profile.raw.get("meter", "auto")
        self.meter = int(m) if str(m) in ("3", "4") else "auto"
        if self.meter != "auto":
            self.clock.set_meter(self.meter)
        saved = load_settings()
        self.audio_device = (audio_device if audio_device is not None
                             else saved.get("audio_device", profile.inputs.get("audio_device")))
        self.audio_channels = saved.get("audio_channels")       # [first, second] (1-based) or None
        self._demo_on = False
        self.demo = demo
        self.analyzer: LiveAnalyzer | None = None
        self.audio_status = "not started"
        self.q: queue.Queue = queue.Queue(maxsize=200)
        self.running = False
        self.last_beat: int | None = None
        self.latency = float(profile.outputs.get("output_latency_ms", 0)) / 1000.0
        self.watcher: MidiWatcher | None = None
        self.events_log: list[str] = []
        self._threads: list[threading.Thread] = []
        self._stream = None

    # ------------------------------------------------------------- lifecycle
    async def start(self) -> None:
        self.running = True
        self.link.start(self.clock.bpm)
        if self.demo is not None:
            self._start_demo(self.demo)
        else:
            self._start_audio()
        t = threading.Thread(target=self._analysis_loop, daemon=True)
        t.start()
        self._threads.append(t)
        names = list(self.profile.inputs.get("midi_in") or [])
        self.watcher = MidiWatcher(names, self._on_midi)
        asyncio.get_running_loop().create_task(self._beat_loop())

    def stop(self) -> None:
        self.running = False
        self._stop_audio()
        if self.watcher:
            self.watcher.close()
        self.router.close()

    def _start_audio(self) -> None:
        try:
            import sounddevice as sd
        except Exception as e:
            self.audio_status = f"no audio input ({e}); use --demo to try it without a mic"
            return
        try:
            dev = self.audio_device
            if isinstance(dev, str) and dev.isdigit():
                dev = int(dev)
            info = sd.query_devices(dev, "input")
            sr = int(info["default_samplerate"])
            max_ch = int(info["max_input_channels"])
            chans = [c for c in (self.audio_channels or []) if 1 <= c <= max_ch]
            mapping = chans or list(range(1, min(2, max_ch) + 1))
            self.analyzer = LiveAnalyzer(sr, self.clock, self.center_bpm, self.meter)

            def cb(indata, frames, tinfo, status):
                t0 = time.monotonic() - frames / sr
                try:
                    self.q.put_nowait((indata.copy(), t0))
                except queue.Full:
                    pass
            self._stream = sd.InputStream(device=dev, channels=len(mapping), mapping=mapping, samplerate=sr,
                                          blocksize=512, callback=cb)
            self._stream.start()
            ch_txt = "+".join(str(c) for c in mapping)
            self.audio_status = f"listening: {info['name']} (in {ch_txt}) @ {sr} Hz"
        except Exception as e:
            self.audio_status = f"audio input failed: {e}"

    def _stop_audio(self) -> None:
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None

    def audio_inputs(self) -> list[dict]:
        try:
            import sounddevice as sd
            return [{"index": i, "name": d["name"], "channels": int(d["max_input_channels"])}
                    for i, d in enumerate(sd.query_devices()) if d["max_input_channels"] > 0]
        except Exception:
            return []

    def set_source(self, device, channels: list[int] | None) -> None:
        """Switch what the assistant listens to (and remember it for next time)."""
        self._demo_on = False
        self._stop_audio()
        with self.lock:
            while not self.q.empty():
                self.q.get_nowait()
        self.audio_device = device
        self.audio_channels = channels
        save_settings({"audio_device": device, "audio_channels": channels})
        self._start_audio()
        self._note(f"listening to {self.audio_status.removeprefix('listening: ')}")

    def _start_demo(self, path: str) -> None:
        from .synth import make_track
        if path and path != "synth":
            from .timecoder import load_audio
            y, sr = load_audio(path)
            name = path
        else:
            y, sr, _ = make_track(layout=(("silence", 2), ("intro", 8), ("groove", 16), ("breakdown", 8),
                                          ("build", 8), ("drop", 16), ("groove", 8), ("outro", 8), ("silence", 3)))
            name = "synthetic track"
        self.analyzer = LiveAnalyzer(sr, self.clock, self.center_bpm, self.meter)
        self.audio_status = f"demo: playing {name} into the analyzer (no sound out)"
        self._demo_on = True

        def feeder():
            block = 512
            start = time.monotonic()
            i = 0
            while self.running and self._demo_on:
                t0 = start + i / sr
                wait = t0 + block / sr - time.monotonic()
                if wait > 0:
                    time.sleep(wait)
                self.q.put((y[i:i + block], t0))
                i += block
                if i + block >= len(y):
                    i = 0
                    start = time.monotonic()
                    with self.lock:
                        self.analyzer = LiveAnalyzer(sr, self.clock, self.center_bpm, self.meter)
        t = threading.Thread(target=feeder, daemon=True)
        t.start()
        self._threads.append(t)

    # --------------------------------------------------------------- analysis
    def _analysis_loop(self) -> None:
        while self.running:
            try:
                block, t0 = self.q.get(timeout=0.2)
            except queue.Empty:
                continue
            with self.lock:
                if self.analyzer is None:
                    continue
                self.analyzer.follow_audio = self.link.mode != "follow" or self.link.info()["peers"] == 0
                for e in self.analyzer.feed(block, t0):
                    self._on_analysis_event(e)

    def _on_analysis_event(self, e) -> None:
        kind = e[0]
        if kind == "section":
            now = time.monotonic()
            pos = self.clock.position_at(now)
            self.apply(self.director.on_section(e[1], e[2], pos, self.analyzer.structure.state, now))
            self._note(f"section: {e[1]} (bar {e[2] + 1})")
        elif kind == "drop":
            self._note(f"drop heard at {self.clock.position(e[1]).label()}")
            self.apply(self.director.on_drop_detected(e[1], self.analyzer.structure.state, time.monotonic()))
        elif kind == "song_start":
            self._note("song started")
        elif kind == "song_change":
            st = self.analyzer.structure.state
            self._note(f"new song blended in (song {st.song_number}{', ' + st.key if st.key else ''})")
            self.director.on_song_change()
        elif kind == "song_end":
            self._note("song ended: waiting for the next one")
        elif kind == "anchored":
            self._note("tempo found: bars counted from the song start")
        elif kind == "phrase_lock":
            self._note(f"phrase locked in at {self.clock.position(e[1]).label()}")
        elif kind == "drop_cancel":
            self._note("that was a lone hit, not a drop: back to where we were")
        elif kind == "meter":
            self._note(f"meter: {e[1]}/4")
        elif kind == "downbeat_auto":
            self._note("downbeat moved (auto)")
        elif kind == "phrase_auto":
            self._note("phrase start moved (auto)")

    def _note(self, msg: str) -> None:
        self.events_log.insert(0, f"{time.strftime('%H:%M:%S')}  {msg}")
        del self.events_log[30:]

    # ------------------------------------------------------------------ beats
    async def _beat_loop(self) -> None:
        while self.running:
            now = time.monotonic()
            with self.lock:
                self.link.sync(self.clock, now)
                b = math.floor(self.clock.beat_at(now + self.latency))
                if self.last_beat is None or b < self.last_beat - 8:
                    self.last_beat = b
                self.router.beat_seconds = self.clock.period
                if b > self.last_beat:
                    # after a stall only catch up the last beat; never machine-gun old cues
                    for beat in range(max(self.last_beat + 1, b), b + 1):
                        struct = self._struct()
                        self.apply(self.director.on_beat(self.clock.position(beat), struct, now))
                    self.last_beat = b
            await asyncio.sleep(0.002)

    def _struct(self):
        from .analysis import StructureState
        return self.analyzer.structure.state if self.analyzer else StructureState()

    def apply(self, acts: list[Act]) -> None:
        for a in acts:
            if a.kind == "on":
                self.router.fire(a.cue, a.why)
            else:
                self.router.release(a.cue, a.why)

    # ------------------------------------------------------------------ MIDI in
    def _on_midi(self, msg: dict, port: str) -> None:
        typ = msg.get("type")
        if typ not in ("note_on", "note_off", "control_change"):
            return
        # the assistant's own buttons
        for cmd, m in (self.profile.controls or {}).items():
            if msg.get("channel") == int(m.get("ch", 16)) - 1 and (
                    (typ == "note_on" and msg.get("note") == m.get("note") and msg.get("velocity", 0) > 0)
                    or (typ == "control_change" and msg.get("control") == m.get("cc") and msg.get("value", 0) > 0)):
                self.command({"cmd": cmd})
                return
        cue = self.profile.match_input(msg)
        if cue is None:
            return
        on = typ != "note_off" and msg.get("velocity", msg.get("value", 127)) > 0
        toggle = self.profile.release_style(cue.group) == "toggle"
        if toggle and not on:
            return                      # a toggle's key coming back up changes nothing
        with self.lock:
            beat = round(self.clock.beat_at(time.monotonic()))
            if toggle and cue.id in self.director.user_open:
                on = False              # pressing a lit toggle turns it off
            self.director.note_user_cue(cue, on, beat)

    # ---------------------------------------------------------------- commands
    def command(self, c: dict) -> dict:
        cmd = c.get("cmd")
        now = time.monotonic()
        d = self.director
        with self.lock:
            beat = round(self.clock.beat_at(now))
            if cmd == "mode":
                acts = d.cull_all(beat) if c.get("mode") != d.mode else []
                d.mode = c.get("mode", d.mode)
                self.apply(acts)
            elif cmd == "start_set":
                d.start_set(now, float(c.get("minutes") or d.settings.set_minutes))
                self._note(f"set started: {d.settings.set_minutes:g} min")
            elif cmd == "downbeat":
                self.clock.mark_downbeat(now)
                if self.link.mode == "follow":
                    self.link.shift = (self.clock.downbeat_offset - self.link.base_offset) % 4
                self._note("downbeat set by hand")
            elif cmd == "phrase":
                self.clock.mark_phrase(now)
                if self.link.mode == "follow":
                    self.link.shift = (self.clock.downbeat_offset - self.link.base_offset) % 4
                self._note("phrase start set by hand")
            elif cmd in ("shift_beat", "one_earlier", "one_later"):
                # "the ONE is really a beat later/earlier": too late to tap it, too close to the drop to wait
                n = -1 if cmd == "one_earlier" else 1 if cmd == "one_later" else int(c.get("n", 1))
                self.clock.shift_downbeat(n)
                if self.link.mode == "follow":
                    self.link.shift = (self.clock.downbeat_offset - self.link.base_offset) % self.clock.beats_per_bar
                d.shift_targets(n)
                st = self._struct()
                if st.drop_expected_beat is not None:
                    st.drop_expected_beat += n
                self._note(f"ONE moved {'later' if n > 0 else 'earlier'} by {abs(n)} beat{'s' if abs(n) != 1 else ''}")
            elif cmd == "half_beat":
                # locked to the offbeat: slide the whole grid half a beat
                self.clock.nudge(self.clock.period / 2)
                self.clock.tempo_locked = True
                self._note("grid moved half a beat")
            elif cmd == "meter":
                m = c.get("value", "auto")
                if m in (3, 4, "3", "4"):
                    self.clock.set_meter(int(m))
                    self._note(f"meter set to {int(m)}/4")
                else:
                    self.clock.meter_locked = False
                if self.analyzer:
                    self.analyzer.structure.meter_mode = "auto" if m not in (3, 4, "3", "4") else int(m)
                if self.link.link is not None:
                    self.link.link.quantum = self.clock.beats_per_bar
                    self.link.quantum = self.clock.beats_per_bar
            elif cmd == "shift_bar":
                self.clock.shift_phrase(int(c.get("n", 1)))
            elif cmd == "auto_grid":
                self.clock.downbeat_locked = self.clock.phrase_locked = self.clock.tempo_locked = False
                self.clock.meter_locked = False
            elif cmd == "nudge_ms":
                # the beat follower keeps this nudge instead of pulling the grid back
                self.clock.nudge(float(c.get("ms", 0)) / 1000.0)
            elif cmd == "new_song":
                # a person says a new song is playing: new fingerprint and song clock, same grid
                if self.analyzer:
                    stt = self.analyzer.structure
                    bar = self.clock.position_at(now).bar
                    stt.songs.new_song(bar)
                    stt.state.song_number = stt.songs.count
                    stt.state.song_start_t = now
                    stt.state.key = ""
                    stt._song_rms = []
                d.on_song_change()
                self._note("new song (by hand)")
            elif cmd == "resync":
                # forget nudges and snap the grid onto the beat we hear right now
                self.clock.phase_trim = 0.0
                if self.analyzer:
                    self.analyzer.resync_requested = True
                self._note("resync: grid snapped to the beat")
            elif cmd == "bpm_nudge":
                self.clock.set_bpm(self.clock.bpm + float(c.get("delta", 0.1)), now)
                self.clock.tempo_locked = True
            elif cmd == "source":
                dev = c.get("device")
                chans = c.get("channels")
                threading.Thread(target=self.set_source, args=(dev, chans), daemon=True).start()
            elif cmd == "tap":
                bpm = self.clock.tap(now)
                if bpm:
                    self._note(f"tap tempo {bpm:.1f}")
            elif cmd == "bpm":
                self.clock.set_bpm(float(c["bpm"]), now)
                self.clock.tempo_locked = True
            elif cmd == "half":
                self.clock.set_bpm(self.clock.bpm / 2, now)
            elif cmd == "double":
                self.clock.set_bpm(self.clock.bpm * 2, now)
            elif cmd == "lock_tempo":
                self.clock.tempo_locked = bool(c.get("on", not self.clock.tempo_locked))
            elif cmd in ("drop", "drop_next"):
                bars = c.get("bars")
                if bars is None:
                    target = self.clock.next_boundary_beat(beat, self.clock.phrase_bars)
                else:
                    target = self.clock.next_boundary_beat(beat + int(bars) * 4 - 1, 1)
                d.request_drop(target, c.get("size"))
                self._note(f"drop requested at {self.clock.position(target).label()}"
                           + (f", size {c.get('size')}" if c.get("size") else ""))
            elif cmd == "drop_size":
                d.steer.drop_size = int(c["size"]) if c.get("size") else None
            elif cmd == "drop_now":
                # it dropped, right now: fire the drop and take this beat as the top of a phrase
                b = self.clock.mark_phrase(now)
                if self.link.mode == "follow":
                    self.link.shift = (self.clock.downbeat_offset - self.link.base_offset) % self.clock.beats_per_bar
                if self.analyzer:
                    self.analyzer.structure.force_drop(b)
                d.request_drop(None, d.steer.drop_size)
                d.drop_fired_beat = None
                self.apply(d._fire_drop(b, self._struct(), now, "drop (by hand)"))
                self._note(f"drop by hand at {self.clock.position(b).label()}")
            elif cmd == "build_now":
                # the build starts now; aim the drop at the next phrase top (at least 2 bars away)
                b = round(self.clock.beat_at(now))
                target = self.clock.next_boundary_beat(b, self.clock.phrase_bars)
                if target - b < 2 * self.clock.beats_per_bar:
                    target += self.clock.phrase_bars * self.clock.beats_per_bar
                if self.analyzer:
                    self.analyzer.structure.force_build(b, target)
                d.request_drop(target, c.get("size") or d.steer.drop_size)
                if d.mode in ("opener", "headliner"):
                    size = d.drop_size(now, self._struct())
                    self.apply(d._look("build", min(d.ceiling(now), 4, max(size, 3)), b, "build (by hand)", change=True))
                    d.last_look_bar = self.clock.position(b).bar
                self._note(f"build by hand: drop at {self.clock.position(target).label()}")
            elif cmd == "cancel_drop":
                d.request_drop(None, None)
            elif cmd == "bigger":
                d.nudge(+1)
            elif cmd == "smaller":
                d.nudge(-1)
            elif cmd == "hold":
                d.steer.hold = bool(c.get("on", not d.steer.hold))
            elif cmd == "blackout":
                self.apply(d.set_blackout(bool(c.get("on", not d.steer.blackout)), beat))
            elif cmd == "cull":
                self.apply(d.cull_all(beat))
            elif cmd == "cull_one":
                cue = self.profile.cue(c.get("cue", ""))
                if cue:
                    d.user_open.pop(cue.id, None)
                    self.apply([Act("off", cue, "culled", beat)])
            elif cmd == "fire":
                cue = self.profile.cue(c.get("cue", ""))
                if cue:
                    self.apply(d.fire_manual(cue, beat))
            elif cmd == "release":
                cue = self.profile.cue(c.get("cue", ""))
                if cue:
                    if d.active.get(cue.group, (None,))[0] is cue:
                        del d.active[cue.group]
                    self.apply([Act("off", cue, "manual release", beat)])
            elif cmd == "link":
                self.link.set_mode(c.get("mode", "off"))
                if self.link.mode != "follow":
                    self.clock.tempo_locked = False
            elif cmd == "safety":
                d.settings.copilot_safety = c.get("value", "auto")
            elif cmd == "autocull":
                d.settings.copilot_autocull = bool(c.get("on"))
            elif cmd == "latency":
                self.latency = float(c.get("ms", 0)) / 1000.0
            else:
                return {"ok": False, "error": f"unknown command {cmd}"}
        return {"ok": True}

    # ------------------------------------------------------------------- state
    def state(self) -> dict:
        now = time.monotonic()
        with self.lock:
            pos = self.clock.position_at(now)
            frac = self.clock.beat_at(now) - pos.beat
            st = self._struct()
            d = self.director
            drop_beat, conf = d.drop_target(st)
            drop = None
            if drop_beat is not None and drop_beat >= pos.beat:
                drop = {"beats": drop_beat - pos.beat, "label": self.clock.position(drop_beat).label(),
                        "countdown": countdown(drop_beat - pos.beat, self.clock.beats_per_bar),
                        "confidence": round(conf, 2), "size": d.drop_size(now, st),
                        "requested": d.steer.drop_beat is not None}
            a = self.analyzer
            return {
                "bpm": round(self.clock.bpm, 2),
                "meter": self.clock.beats_per_bar, "meter_locked": self.clock.meter_locked,
                "pos": {"label": pos.label(), "beat_in_bar": pos.beat_in_bar,
                        "beats_per_bar": self.clock.beats_per_bar,
                        "bar_in_phrase": pos.bar_in_phrase, "phrase_bars": self.clock.phrase_bars,
                        "frac": round(frac, 3)},
                "grid": {"downbeat_locked": self.clock.downbeat_locked, "phrase_locked": self.clock.phrase_locked,
                         "tempo_locked": self.clock.tempo_locked,
                         "tempo_conf": round(a.tempo_conf, 2) if a else 0,
                         "phase_conf": round(a.phase_conf, 2) if a else 0},
                "audio": {"status": self.audio_status, "level_db": round(a.level_db, 1) if a else -90,
                          "device": self.audio_device, "channels": self.audio_channels},
                "song": {"playing": st.song_active, "number": st.song_number, "key": st.key,
                         "change": round(st.change_score, 1),
                         "seconds": round(now - st.song_start_t) if st.song_active and st.song_start_t else 0},
                "trim_ms": round(self.clock.phase_trim * 1000),
                "section": st.section, "energy": round(st.energy, 2),
                "build_bars": st.build_bars, "drop": drop,
                "ceiling": d.ceiling(now), "progress": round(d.progress(now), 3),
                "set_started": d.set_start is not None,
                "director": d.snapshot(),
                "stale": [{"id": c.id, "name": c.name, "why": w} for c, w in d.stale_cues(pos, st)]
                if d.mode == "copilot" else [],
                "link": self.link.info(),
                "midi": {"out": self.router.midi_status, "in": self.watcher.status if self.watcher else []},
                "log": list(self.router.log)[:14],
                "events": self.events_log[:12],
                "latency_ms": round(self.latency * 1000),
            }

    def info(self) -> dict:
        return {
            "profile": self.profile.name,
            "version": __version__,
            "cues": [{"id": c.id, "name": c.name, "group": c.group, "energy": c.energy,
                      "zone": c.zone, "tags": c.tags} for c in self.profile.cues],
            "inputs": self.audio_inputs(),
            "groups": [{"name": g, "mode": self.profile.group_mode(g)} for g in self.profile.groups()],
            "ports": list_midi_ports(),
        }
