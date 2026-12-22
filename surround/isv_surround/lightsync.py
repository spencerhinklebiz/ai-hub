"""Light sync: sends the surround system's beats, drops and moves to the
lighting and video software (OSC and MIDI), and lets the lights or the LD/VJ
Assistant drive the sound (OSC in).

OSC out (to every enabled target):
  /isv/surround/beat      i beat_in_bar (1-4), i beat_number, f bpm
  /isv/surround/drop
  /isv/surround/breakdown
  /isv/surround/chase     i step, i speaker_index, s speaker_id, f x, f y
  /isv/surround/fx        s name, s state
  /isv/surround/object    s name, f x, f y, f level   (x, y in -1..1, ~20 per second)

OSC in (port osc_listen_port, default 9100):
  /isv/surround/beat [i beat_in_bar] [f bpm]   external beat (e.g. LD/VJ Assistant)
  /isv/surround/bpm f
  /isv/surround/tap
  /isv/surround/downbeat
  /isv/surround/drop                          act as if a drop was detected
  /isv/surround/trigger s effect.action        e.g. "flyby.fire", "reverb.throw"
  /isv/surround/set s key, f|i|s value         e.g. "orbit.feedback" 0.7

MIDI out (virtual port "ISV Surround", channel 1):
  note 36 = downbeat, 37 = other beats, 38 = drop, 39 = breakdown,
  48 + speaker index = chase step, 60.. = effect fired (see FX_NOTES)
MIDI in (optional port): clock + start; notes 60-67 fire FX_NOTES; CC 20-28 set
the effect levels in ALL_EFFECTS order."""
from __future__ import annotations

import socket
import threading
import time

from . import osc

FX_NOTES = {"flyby": 60, "throw": 61, "grow": 62, "freeze": 63, "tap": 64, "downbeat": 65, "drop": 66, "chase": 67}
NOTE_ACTIONS = {60: ("trigger", "flyby.fire"), 61: ("trigger", "reverb.throw"), 62: ("trigger", "reverb.grow"),
                63: ("toggle", "grains.freeze"), 64: ("tap", None), 65: ("downbeat", None), 66: ("drop", None),
                67: ("toggle", "chase.on")}


class LightSync:
    def __init__(self, settings: dict, command, log=None):
        self.settings = settings
        self.command = command  # callable(dict) -> None, goes to the engine
        self.log = log or (lambda m: None)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setblocking(False)
        self.listen_sock = None
        self.midi_out = None
        self.midi_in = None
        self.status = {"osc_in": "off", "midi_out": "off", "midi_in": "off"}
        self.pending_off: list[tuple[float, int]] = []
        self.sent = 0
        self.received = 0
        self._stop = False

    # -- lifecycle -----------------------------------------------------------
    def start(self) -> None:
        port = int(self.settings.get("osc_listen_port", 9100))
        try:
            self.listen_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.listen_sock.bind(("0.0.0.0", port))
            self.listen_sock.settimeout(0.5)
            threading.Thread(target=self._listen, daemon=True).start()
            self.status["osc_in"] = f"listening on {port}"
        except OSError as e:
            self.status["osc_in"] = f"could not open port {port}: {e}"
        self._open_midi()

    def stop(self) -> None:
        self._stop = True

    def _open_midi(self) -> None:
        try:
            import mido  # noqa: F401
        except ImportError:
            self.status["midi_out"] = self.status["midi_in"] = "MIDI needs: pip install mido python-rtmidi"
            return
        import mido
        name = self.settings.get("midi_out") or ""
        if name:
            try:
                self.midi_out = mido.open_output(name, virtual=True)
                self.status["midi_out"] = f"virtual port '{name}'"
            except Exception as e:  # rtmidi missing, or virtual ports unsupported (Windows)
                try:
                    self.midi_out = mido.open_output(name)
                    self.status["midi_out"] = f"port '{name}'"
                except Exception:
                    self.status["midi_out"] = f"unavailable: {e}"
        name_in = self.settings.get("midi_in") or ""
        if name_in:
            try:
                self.midi_in = mido.open_input(name_in, callback=self._on_midi)
                self.status["midi_in"] = f"port '{name_in}'"
            except Exception as e:
                self.status["midi_in"] = f"unavailable: {e}"

    # -- outgoing ------------------------------------------------------------
    def _send(self, address: str, *args) -> None:
        pkt = osc.encode(address, *args)
        for t in self.settings.get("osc_targets", []):
            if t.get("on"):
                try:
                    self.sock.sendto(pkt, (t["host"], int(t["port"])))
                    self.sent += 1
                except OSError:
                    pass

    def _note(self, note: int, vel: int = 100) -> None:
        if not self.midi_out:
            return
        import mido
        try:
            self.midi_out.send(mido.Message("note_on", note=note, velocity=vel, channel=0))
            self.pending_off.append((time.monotonic() + 0.08, note))
        except Exception:
            pass

    def flush_notes(self) -> None:
        if not self.midi_out or not self.pending_off:
            return
        import mido
        now = time.monotonic()
        keep = []
        for t, note in self.pending_off:
            if t <= now:
                try:
                    self.midi_out.send(mido.Message("note_off", note=note, velocity=0, channel=0))
                except Exception:
                    pass
            else:
                keep.append((t, note))
        self.pending_off = keep

    def handle_event(self, ev: dict) -> None:
        t = ev.get("type")
        if t == "beat":
            self._send("/isv/surround/beat", int(ev["in_bar"]), int(ev["beat"]), float(ev["bpm"]))
            self._note(36 if ev["in_bar"] == 1 else 37, 110 if ev["in_bar"] == 1 else 80)
        elif t == "drop":
            self._send("/isv/surround/drop")
            self._note(38)
        elif t == "breakdown":
            self._send("/isv/surround/breakdown")
            self._note(39)
        elif t == "chase":
            self._send("/isv/surround/chase", int(ev["step"]), int(ev["index"]), str(ev["speaker"]),
                       float(ev["x"]), float(ev["y"]))
            self._note(48 + int(ev["index"]) % 12)
        elif t == "fx":
            self._send("/isv/surround/fx", str(ev["name"]), str(ev["state"]))
            if ev.get("state") == "start" and ev["name"] in FX_NOTES:
                self._note(FX_NOTES[ev["name"]])
        self.flush_notes()

    def send_objects(self, objects: list, geom: dict) -> None:
        if not self.settings.get("send_objects", True):
            return
        for name, x, y, lvl in objects:
            self._send("/isv/surround/object", str(name), float(x / geom["rx"]), float(y / geom["ry"]), float(lvl))

    # -- incoming ------------------------------------------------------------
    def _listen(self) -> None:
        while not self._stop:
            try:
                data, _ = self.listen_sock.recvfrom(4096)
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                for addr, args in osc.decode(data):
                    self.received += 1
                    self.handle_osc(addr, args)
            except Exception as e:  # malformed packet: ignore, keep listening
                self.log(f"bad OSC packet: {e}")

    def handle_osc(self, addr: str, args: list) -> None:
        a = addr.rstrip("/")
        if a == "/isv/surround/beat":
            ib = int(args[0]) if args else None
            bpm = float(args[1]) if len(args) > 1 else None
            self.command({"t": "ext_beat", "in_bar": ib, "bpm": bpm})
        elif a == "/isv/surround/bpm" and args:
            self.command({"t": "bpm", "v": float(args[0])})
        elif a == "/isv/surround/tap":
            self.command({"t": "tap"})
        elif a == "/isv/surround/downbeat":
            self.command({"t": "downbeat"})
        elif a == "/isv/surround/drop":
            self.command({"t": "fake_drop"})
        elif a == "/isv/surround/trigger" and args:
            fx, _, action = str(args[0]).partition(".")
            self.command({"t": "trigger", "fx": fx, "a": action})
        elif a == "/isv/surround/set" and len(args) >= 2:
            self.command({"t": "set", "k": str(args[0]), "v": args[1]})

    def _on_midi(self, msg) -> None:
        if msg.type == "clock":
            self.command({"t": "midi_tick"})
        elif msg.type == "start":
            self.command({"t": "midi_start"})
        elif msg.type == "note_on" and msg.velocity > 0 and msg.note in NOTE_ACTIONS:
            kind, target = NOTE_ACTIONS[msg.note]
            if kind == "trigger":
                fx, _, action = target.partition(".")
                self.command({"t": "trigger", "fx": fx, "a": action})
            elif kind == "toggle":
                self.command({"t": "toggle", "k": target})
            elif kind == "tap":
                self.command({"t": "tap"})
            elif kind == "downbeat":
                self.command({"t": "downbeat"})
            elif kind == "drop":
                self.command({"t": "fake_drop"})
        elif msg.type == "control_change" and 20 <= msg.control <= 28:
            from .effects import ALL_EFFECTS
            idx = msg.control - 20
            if idx < len(ALL_EFFECTS):
                self.command({"t": "set", "k": f"{ALL_EFFECTS[idx].name}.level", "v": msg.value / 127.0 * 1.5})
