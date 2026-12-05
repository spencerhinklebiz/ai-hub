"""Live engine: audio in -> analysis -> beat scheduler -> director -> MIDI/OSC."""
from __future__ import annotations

import asyncio
import json
import logging
import math
import queue
import threading
import time
from collections import deque
from pathlib import Path

from . import __version__
from .analysis import LiveAnalyzer
from .clock import BeatClock, countdown
from .connect import FeedbackState, OscInput, ResolumeAPI, playing_now
from .director import Act, Director, Settings
from .dmxwatch import SACNMonitor
from .learn import Learner
from .link import LinkSync
from .outputs import MidiWatcher, Router, list_midi_ports
from .profile import Profile
from .taste import Taste
from .recorder import Recorder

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
                 audio_device=None, demo: str | None = None, meter: str | int | None = None,
                 profile_path: str | None = None, taste_path: str | None = None):
        self.profile = profile
        self.lock = threading.RLock()
        self.clock = BeatClock(bpm=center_bpm, anchor=time.monotonic(), phrase_bars=profile.phrase_bars)
        self.director = Director(profile, self.clock, mode=mode, settings=Settings(set_minutes=set_minutes))
        # what it has learned from watching you (a dry run, like the tests, never writes it)
        self.taste = Taste(taste_path).load() if (taste_path or not dry_run) else Taste()
        self._keep_taste = bool(taste_path) or not dry_run
        self._taste_saved = time.monotonic()
        self.director.start_learning(self.taste)
        self.director.set_mode(mode)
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
        self.errors = 0                 # problems caught and survived (shown on the page)
        self._lateness = deque(maxlen=512)     # ms each beat went out after its moment
        self.profile_path = profile_path
        self.osc_in = None
        self.feedback = FeedbackState(profile)
        self._feedback_port = None
        self.feedback_status = "off"
        ra = profile.outputs.get("resolume_api")
        self.resolume = ResolumeAPI(ra.get("host", "127.0.0.1"), int(ra.get("port", 8080))) if ra else None
        self.resolume_status = "off" if not ra else "not reached yet"
        self.resolume_playing: dict[int, str] = {}
        self._lk_bpm_sent = 0.0
        self.dmx = None                       # Lightkey's sACN output, to see the rig answer
        self.recorder = Recorder()
        self.learner = Learner(self)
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
        loop = asyncio.get_running_loop()
        loop.create_task(self._beat_loop())
        # two-way: OSC commands in, Lightkey's MIDI feedback in, Resolume's state in
        port = self.profile.inputs.get("osc_port", 9000)
        if port and not self.router.dry_run:
            self.osc_in = OscInput(int(port), lambda c: loop.call_soon_threadsafe(self.command, c))
        self._open_feedback()
        if self.profile.inputs.get("sacn", True) and not self.router.dry_run:
            self.dmx = SACNMonitor(tuple(self.profile.inputs.get("sacn_universes", (1, 2, 3, 4))))
        if self.resolume is not None and not self.router.dry_run:
            loop.create_task(self._resolume_loop())

    def save_taste(self, force: bool = False) -> None:
        if self._keep_taste and self.taste.dirty and (force or time.monotonic() - self._taste_saved > 60):
            try:
                self.taste.save()
            except OSError as e:
                log.warning("couldn't save what it learned: %s", e)
            self._taste_saved = time.monotonic()

    def stop(self) -> None:
        self.running = False
        self.save_taste(force=True)
        self.recorder.stop()
        self._stop_audio()
        if self.osc_in:
            self.osc_in.close()
        if self.dmx:
            self.dmx.close()
        if self._feedback_port is not None:
            try:
                self._feedback_port.close()
            except Exception:
                pass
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
            max_ch = int(info["max_input_channels"])
            if max_ch < 1:
                raise RuntimeError(f"{info['name']} has no inputs")
            chans = [c for c in (self.audio_channels or []) if 1 <= c <= max_ch]
            mapping = chans or list(range(1, min(2, max_ch) + 1))
            # a live stream can't pick channels itself: open enough of them, keep the ones asked for
            pick = [c - 1 for c in mapping]
            self._audio_peak = 0.0
            stream, sr, last = None, 0, None
            rates = [int(info["default_samplerate"]), 48000, 44100]
            for rate in dict.fromkeys(rates):
                sr = rate

                def cb(indata, frames, tinfo, status, sr=rate):
                    t0 = time.monotonic() - frames / sr
                    block = indata[:, pick]
                    peak = float(abs(block).max()) if frames else 0.0
                    if peak > self._audio_peak:
                        self._audio_peak = peak
                    try:
                        self.q.put_nowait((block.copy(), t0))
                    except queue.Full:
                        pass
                try:
                    stream = sd.InputStream(device=dev, channels=max(mapping), samplerate=rate,
                                            blocksize=512, dtype="float32", callback=cb)
                    break
                except Exception as e:          # this rate didn't open: try the next
                    last = e
            if stream is None:
                raise last or RuntimeError("couldn't open the input")
            self.analyzer = LiveAnalyzer(sr, self.clock, self.center_bpm, self.meter)
            stream.start()
            self._stream = stream
            self._audio_started = time.monotonic()
            ch_txt = "+".join(str(c) for c in mapping)
            self.audio_status = f"listening: {info['name']} (in {ch_txt}) @ {sr} Hz"
        except Exception as e:
            self.audio_status = f"audio input failed: {e}"

    # ------------------------------------------------------------ connections
    def _open_feedback(self) -> None:
        """A MIDI port Lightkey can send its cue feedback to ("Send Feedback To")."""
        name = self.profile.inputs.get("lightkey_feedback", "LDVJ Assistant Feedback")
        if not name or self.router.dry_run:
            return
        try:
            import mido
            existing = next((n for n in mido.get_input_names() if name.lower() in n.lower()), None)
            cb = lambda m: self._on_feedback(m.dict())  # noqa: E731
            self._feedback_port = (mido.open_input(existing, callback=cb) if existing
                                   else mido.open_input(name, virtual=True, callback=cb))
            self.feedback_status = f"waiting for Lightkey on '{name}'"
        except Exception as e:
            self.feedback_status = f"unavailable ({e})"

    def _on_feedback(self, msg: dict) -> None:
        """Lightkey says a cue went on or off: keep our picture of the rig true."""
        res = self.feedback.handle(msg)
        if res is None:
            return
        cue_id, on = res
        self.feedback_status = "Lightkey feedback: live"
        cue = self.profile.cue(cue_id)
        d = self.director
        with self.lock:
            beat = round(self.clock.beat_at(time.monotonic()))
            mode = self.profile.group_mode(cue.group)
            if mode in ("look", "layer"):
                cur = d.active.get(cue.group)
                if on:
                    d.active[cue.group] = (cue, beat)
                elif cur and cur[0].id == cue_id:
                    del d.active[cue.group]
            if d.mode in ("copilot", "learn"):
                d.note_user_cue(cue, on, beat)

    async def _resolume_loop(self) -> None:
        loop = asyncio.get_running_loop()
        while self.running:
            try:
                layers = await loop.run_in_executor(None, self.resolume.layers)
                self.resolume_playing = playing_now(layers)
                self.resolume_status = "connected"
            except Exception as e:
                self.resolume_status = f"not reachable ({type(e).__name__}); turn on Preferences > Webserver"
            await asyncio.sleep(2.0)

    def _send_status(self, pos) -> None:
        """Beat-by-beat status for Companion / TouchOSC / anything listening (outputs.osc.status)."""
        st = self._struct()
        d = self.director
        drop_beat, conf = d.drop_target(st)
        cd = countdown(drop_beat - pos.beat, self.clock.beats_per_bar) if drop_beat and drop_beat > pos.beat else ""
        song = f"song {st.song_number}" + (f" · {st.key}" if st.key else "") if st.song_active else "no song"
        for addr, val in (("/ldvj/status/bpm", float(round(self.clock.bpm, 2))), ("/ldvj/status/position", pos.label()),
                          ("/ldvj/status/section", st.section), ("/ldvj/status/countdown", cd),
                          ("/ldvj/status/song", song)):
            self.router.send_raw_osc("status", addr, val)

    def _lightkey_beat(self, pos) -> None:
        """Keep Lightkey's own beat engine on our tempo and ONE (outputs.lightkey.sync_beat).

        Never while Ableton Link is on: /beat/tempo puts Lightkey's tempo back on manual,
        which knocks it off Link. With Link, Lightkey follows the Link session by itself."""
        lk = self.profile.outputs.get("lightkey") or {}
        if not lk.get("sync_beat", True) or "lightkey" not in self.router.osc or self.link.mode != "off":
            return
        if abs(self.clock.bpm - self._lk_bpm_sent) > 0.1:
            self.router.send_raw_osc("lightkey", "/beat/tempo", float(round(self.clock.bpm, 2)))
            self._lk_bpm_sent = self.clock.bpm
        if pos.is_phrase_start and self._struct().song_active:
            self.router.send_raw_osc("lightkey", "/beat/syncDownbeat")

    def record(self, on: bool, audio: bool = True) -> dict:
        if on and not self.recorder.on:
            sr = self.analyzer.sr if self.analyzer else 0
            folder = self.recorder.start(sr, audio=audio)
            self._note(f"recording the set to {folder.name}")
        elif not on and self.recorder.on:
            summary = self.recorder.stop()
            self._note(f"recording saved ({summary['seconds']} s)")
        return {"ok": True}

    def all_off(self) -> None:
        """Reset the rig: every Lightkey cue off by name, MIDI all-notes-off, Resolume's piano
        clips let go, and the assistant forgets what it thought was up. The cure for "the rig
        and the assistant disagree"."""
        d = self.director
        d.active.clear()
        d.accents.clear()
        d.user_open.clear()
        d.steer.blackout = False
        for cue in self.profile.cues:
            if self.router.lightkey_by_osc(cue):
                self.router.release(cue, "all off")
            elif any("osc" in a and "off_args" in a["osc"] for a in cue.on):
                self.router.release(cue, "all off")
        chans = {int(a["midi"].get("ch", 1)) for c in self.profile.cues for a in c.on if "midi" in a}
        sent = [self.router.send_action({"midi": {"cc": 123, "ch": ch, "value": 0}})   # all notes off
                for ch in sorted(chans)]
        self.router.log.appendleft({"t": time.time(), "cue": "all_off", "name": "All off", "kind": "off",
                                    "why": "all notes off", "sent": sent})
        self._note("all off: rig reset")

    def timing(self) -> dict:
        """How late cues go out after their beat (ms): typical, 95th percentile, worst."""
        if not self._lateness:
            return {}
        v = sorted(self._lateness)
        return {"p50": round(v[len(v) // 2], 1), "p95": round(v[int(len(v) * 0.95)], 1), "max": round(v[-1], 1)}

    def reload_profile(self, path) -> None:
        """Use a newly saved rig (Setup tab) without restarting the show."""
        from .profile import load_profile
        new = load_profile(path)
        with self.lock:
            self.profile = new
            self.director.profile = new
            self.director._fixtures = None
            if self.director.shadow is not None:
                self.director.shadow.profile, self.director.shadow._fixtures = new, None
            self.router.profile = new
            self.feedback = FeedbackState(new)
            self.profile_path = str(path)

    def _stop_audio(self) -> None:
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None

    def _audio_hint(self) -> str:
        """The input status, plus a plain warning when the input delivers pure digital silence:
        on a Mac that almost always means the Terminal isn't allowed to use the microphone."""
        st = self.audio_status
        started = getattr(self, "_audio_started", None)
        if (st.startswith("listening") and self._stream is not None and started
                and time.monotonic() - started > 4 and getattr(self, "_audio_peak", 1.0) == 0.0):
            return (st + " - but hearing pure silence. On a Mac: System Settings > Privacy & Security > "
                    "Microphone > turn on Terminal, then restart the assistant. Or pick another input.")
        return st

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
            if self.recorder.on:
                self.recorder.audio(block, t0)
            with self.lock:
                if self.analyzer is None:
                    continue
                self.analyzer.follow_audio = self.link.mode != "follow" or self.link.info()["peers"] == 0
                try:
                    for e in self.analyzer.feed(block, t0):
                        self._on_analysis_event(e)
                except Exception:
                    # never let one bad block stop the show: log it and keep listening
                    self.errors += 1
                    log.exception("analysis error (keeps running)")

    def _on_analysis_event(self, e) -> None:
        kind = e[0]
        if self.recorder.on and kind != "drop_expected":
            now = time.monotonic()
            self.recorder.event("analysis", {"event": kind, "detail": list(e[1:]),
                                             "pos": self.clock.position_at(now).label()}, now)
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
            try:
                await self._beat_tick()
            except Exception:
                self.errors += 1
                log.exception("beat loop error (keeps running)")
            await asyncio.sleep(0.002)

    async def _beat_tick(self) -> None:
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
                    pos = self.clock.position(beat)
                    # how late we are versus where the beat (minus "fire early") should be
                    self._lateness.append((now - (self.clock.time_of_beat(beat) - self.latency)) * 1000)
                    self.apply(self.director.on_beat(pos, struct, now))
                    self._send_status(pos)
                    self._lightkey_beat(pos)
                    if self.recorder.on and pos.is_downbeat:
                        self.recorder.event("bar", {
                            "bar": pos.bar, "pos": pos.label(), "bpm": round(self.clock.bpm, 3),
                            "section": struct.section, "energy": round(struct.energy, 2),
                            "song": struct.song_number, "key": struct.key,
                            "grid_conf": round(struct.grid_conf, 2), "trim_ms": round(self.clock.phase_trim * 1000, 1),
                            "input_db": round(getattr(self.analyzer, "input_db", -120), 1)}, now)
                self.last_beat = b
        self.save_taste()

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
        if cmd == "record":
            return self.record(bool(c.get("on", not self.recorder.on)), bool(c.get("audio", True)))
        if self.recorder.on:
            # every correction, with where the assistant thought it was at that moment
            self.recorder.event("you", {**c, "pos": self.clock.position_at(now).label(),
                                        "section": self._struct().section, "bpm": round(self.clock.bpm, 3)}, now)
        d = self.director
        with self.lock:
            beat = round(self.clock.beat_at(now))
            if cmd == "mode":
                acts = d.cull_all(beat) if c.get("mode") != d.mode else []
                d.set_mode(c.get("mode", d.mode))
                self.apply(acts)
                if d.mode == "learn":
                    self._note("Learn mode: you run the lights, the assistant watches and learns")
            elif cmd == "start_set":
                d.start_set(now, float(c.get("minutes") or d.settings.set_minutes))
                self.taste.new_show()           # older shows fade a little: recent habits count most
                self.save_taste(force=True)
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
            elif cmd == "all_off":
                self.all_off()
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
                    if d.mode in ("copilot", "learn"):
                        d.note_user_cue(cue, True, beat)      # your choice: it counts
            elif cmd == "release":
                cue = self.profile.cue(c.get("cue", ""))
                if cue:
                    if d.active.get(cue.group, (None,))[0] is cue:
                        del d.active[cue.group]
                    self.apply([Act("off", cue, "manual release", beat)])
                    if d.mode in ("copilot", "learn"):
                        d.note_user_cue(cue, False, beat)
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
                "audio": {"status": self._audio_hint(), "level_db": round(a.level_db, 1) if a else -90,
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
                "connections": {
                    "lightkey": ("OSC by name" if (self.profile.outputs.get("lightkey") or {}).get("via", "osc") == "osc"
                                 else "MIDI notes"),
                    "lightkey_feedback": self.feedback_status,
                    "lit": sorted(k for k, v in self.feedback.lit.items() if v),
                    "resolume": self.resolume_status,
                    "resolume_playing": {str(k): v for k, v in self.resolume_playing.items()},
                    "osc_in": self.osc_in.status if self.osc_in else "off",
                    "sacn": ("receiving Lightkey's DMX" if self.dmx and self.dmx.live else
                             (self.dmx.status + " (no DMX yet)") if self.dmx else "off"),
                },
                "log": list(self.router.log)[:14],
                "events": self.events_log[:12],
                "latency_ms": round(self.latency * 1000),
                "errors": self.errors,
                "timing_ms": self.timing(),
                "recording": self.recorder.status(),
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
