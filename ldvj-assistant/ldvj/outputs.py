"""MIDI and OSC in/out. Every backend is optional: if a library or port is
missing, the router logs what it would have sent so the rest still runs."""
from __future__ import annotations

import logging
import threading
import time
from collections import deque
from collections.abc import Callable

from .profile import Cue, Profile

log = logging.getLogger("ldvj.out")

try:
    import mido
except Exception:  # pragma: no cover
    mido = None

try:
    from pythonosc.udp_client import SimpleUDPClient
except Exception:  # pragma: no cover
    SimpleUDPClient = None


def list_midi_ports() -> dict:
    if mido is None:
        return {"inputs": [], "outputs": [], "error": "mido not installed"}
    try:
        return {"inputs": mido.get_input_names(), "outputs": mido.get_output_names()}
    except Exception as e:
        return {"inputs": [], "outputs": [], "error": str(e)}


def _find_port(names: list[str], want: str) -> str | None:
    want_l = want.lower()
    return next((n for n in names if want_l in n.lower()), None)


def osc_name(name: str) -> str:
    return "/".join(part.strip().replace(" ", "_") for part in str(name).split("/"))


def lightkey_address(lk: dict, action: str) -> str:
    """The OSC address of a Lightkey cue (or palette preset) for an action."""
    if lk.get("palette"):
        return f"/palette/{osc_name(lk['palette'])}/{action}"
    return f"/live/{osc_name(lk.get('page', '*'))}/cue/{osc_name(lk['cue'])}/{action}"


def parse_lightkey_address(text: str) -> dict | None:
    """Accept a cue name, or an address pasted from Lightkey's External Control > Copy OSC Address."""
    text = (text or "").strip()
    if not text:
        return None
    if text.startswith("/live/"):
        parts = text.split("/")
        # /live/<page>/cue/<cue>/<action>  or  /live/<page>/frame/<n>/cue/<cue>/<action>
        if "cue" in parts:
            i = parts.index("cue")
            return {"page": parts[2], "cue": parts[i + 1].replace("_", " ")}
    if text.startswith("/palette/"):
        path = text[len("/palette/"):].rsplit("/", 1)[0] if text.count("/") > 2 else text[len("/palette/"):]
        return {"palette": path.replace("_", " ")}
    return {"page": "*", "cue": text}


class Router:
    """Sends cue on/off actions to MIDI and OSC, and keeps a short log."""

    def __init__(self, profile: Profile, dry_run: bool = False):
        self.profile = profile
        self.dry_run = dry_run
        self.midi = None
        self.midi_status = "off"
        self.osc: dict[str, object] = {}
        self.log: deque = deque(maxlen=200)
        self.lock = threading.Lock()
        self.beat_seconds = 60.0 / 128          # the engine keeps this in step with the tempo
        self._fades: dict = {}
        if not dry_run:
            self._open()

    def _open(self) -> None:
        out = self.profile.outputs
        name = out.get("midi_out")
        if name and mido is not None:
            try:
                existing = _find_port(mido.get_output_names(), name)
                if existing:
                    self.midi = mido.open_output(existing)
                    self.midi_status = f"port: {existing}"
                else:
                    self.midi = mido.open_output(name, virtual=True)
                    self.midi_status = f"virtual: {name}"
            except Exception as e:
                self.midi_status = f"unavailable ({e})"
                log.warning("MIDI out unavailable: %s", e)
        for tname, t in (out.get("osc") or {}).items():
            if SimpleUDPClient is None:
                break
            try:
                self.osc[tname] = SimpleUDPClient(t.get("host", "127.0.0.1"), int(t["port"]))
            except Exception as e:
                log.warning("OSC target %s unavailable: %s", tname, e)

    def close(self) -> None:
        if self.midi is not None:
            try:
                self.midi.close()
            except Exception:
                pass

    # ---- sending -------------------------------------------------------
    def send_action(self, action: dict, release: bool = False, group_release: str | None = None) -> str:
        if "midi" in action:
            m = action["midi"]
            ch = int(m.get("ch", 1)) - 1
            if "note" in m:
                # release: note-off, or for cues that toggle on each press, the same note again
                style = m.get("release") or group_release or self.profile.outputs.get("midi_release", "note_off")
                toggle = release and style == "toggle"
                vel = 0 if release and not toggle else int(m.get("velocity", 127))
                kind = "note_off" if release and not toggle else "note_on"
                desc = f"MIDI {kind} ch{ch + 1} note {m['note']} vel {vel}"
                if self.midi is not None and mido is not None:
                    self.midi.send(mido.Message(kind, channel=ch, note=int(m["note"]), velocity=vel))
            elif "cc" in m:
                val = int(m.get("off_value", 0)) if release else int(m.get("value", 127))
                desc = f"MIDI cc ch{ch + 1} #{m['cc']} = {val}"
                if self.midi is not None and mido is not None:
                    self.midi.send(mido.Message("control_change", channel=ch, control=int(m["cc"]), value=val))
            else:
                desc = f"MIDI ? {m}"
        elif "osc" in action and "fade" in action["osc"]:
            o = action["osc"]
            f = o["fade"]
            a, b = float(f.get("from", 0.0)), float(f.get("to", 1.0))
            if release:
                a, b = b, a
            secs = float(f.get("beats", 4)) * self.beat_seconds
            desc = f"OSC {o.get('target')} {o['address']} fade {a:g}->{b:g} over {f.get('beats', 4)} beats"
            self._fade(o.get("target", ""), o["address"], a, b, secs)
        elif "osc" in action:
            o = action["osc"]
            args = o.get("off_args", [0]) if release else o.get("args", [1])
            desc = f"OSC {o.get('target')} {o['address']} {args}"
            client = self.osc.get(o.get("target", ""))
            if client is not None:
                client.send_message(o["address"], args if len(args) != 1 else args[0])
        else:
            desc = f"? {action}"
        return desc

    # ---- Lightkey by name (OSC) ------------------------------------------
    def lightkey_by_osc(self, cue: Cue) -> bool:
        lk = self.profile.outputs.get("lightkey") or {}
        return bool(cue.lightkey and cue.lightkey.get("cue")) and lk.get("via", "osc") == "osc"

    def lightkey_send(self, cue: Cue, on: bool) -> str:
        """/live/<page>/cue/<Cue_Name>/activate|deactivate: explicit on and off, so the assistant
        never has to know whether a Lightkey toggle is lit."""
        addr = lightkey_address(cue.lightkey, "activate" if on else "deactivate")
        client = self.osc.get("lightkey")
        if client is not None:
            fade = cue.lightkey.get("fade")
            client.send_message(addr, [float(fade)] if fade is not None else [])
        return f"OSC lightkey {addr}"

    def fire(self, cue: Cue, why: str = "", force_midi: bool = False) -> None:
        with self.lock:
            by_osc = self.lightkey_by_osc(cue) and not force_midi
            sent = [self.lightkey_send(cue, True)] if by_osc else [self.send_action(a) for a in cue.on]
            self.log.appendleft({"t": time.time(), "cue": cue.id, "name": cue.name, "kind": "on",
                                 "why": why, "sent": sent})
        if cue.pulse_beats:
            # a strike/pulse on a piano cue: let go after a fraction of a beat
            t = threading.Timer(cue.pulse_beats * self.beat_seconds, self.release, args=(cue, "pulse"))
            t.daemon = True
            t.start()

    def release(self, cue: Cue, why: str = "", force_midi: bool = False) -> None:
        with self.lock:
            if self.lightkey_by_osc(cue) and not force_midi:
                sent = [self.lightkey_send(cue, False)]
            elif cue.off:
                sent = [self.send_action(a) for a in cue.off]
            else:
                # default release: note-offs for note cues, the off value for piano-mode clips
                # (off_args), a fade back down for fades; plain clip/column triggers need none
                gr = self.profile.release_style(cue.group)
                sent = [self.send_action(a, release=True, group_release=gr) for a in cue.on
                        if ("midi" in a and "note" in a["midi"])
                        or ("osc" in a and ("off_args" in a["osc"] or "fade" in a["osc"]))]
            self.log.appendleft({"t": time.time(), "cue": cue.id, "name": cue.name, "kind": "off",
                                 "why": why, "sent": sent})

    def _fade(self, target: str, address: str, a: float, b: float, secs: float) -> None:
        """Ramp an OSC value (e.g. an FX layer's opacity) in the background; a newer fade on the
        same address takes over from wherever the old one got to."""
        key = (target, address)
        token = object()
        self._fades[key] = token
        client = self.osc.get(target)
        steps = max(1, int(secs * 30))

        def run():
            for i in range(steps + 1):
                if self._fades.get(key) is not token:
                    return
                v = a + (b - a) * i / steps
                if client is not None:
                    client.send_message(address, v)
                if i < steps:
                    time.sleep(secs / steps)
        threading.Thread(target=run, daemon=True).start()

    def send_raw_osc(self, target: str, address: str, *args) -> None:
        client = self.osc.get(target)
        if client is not None:
            try:
                client.send_message(address, list(args) if len(args) != 1 else args[0])
            except OSError:
                pass        # nobody listening is fine


class MidiWatcher:
    """Listens to controllers (co-pilot) and the assistant's own control buttons."""

    def __init__(self, names: list[str], callback: Callable[[dict, str], None]):
        self.ports = []
        self.status = []
        if mido is None or not names:
            return
        try:
            available = mido.get_input_names()
        except Exception as e:
            self.status.append(f"MIDI in unavailable ({e})")
            return
        for want in names:
            name = _find_port(available, want)
            if not name:
                self.status.append(f"not found: {want}")
                continue
            try:
                def cb(msg, _n=name):
                    callback(msg.dict(), _n)
                self.ports.append(mido.open_input(name, callback=cb))
                self.status.append(f"listening: {name}")
            except Exception as e:
                self.status.append(f"{name}: {e}")

    def close(self) -> None:
        for p in self.ports:
            try:
                p.close()
            except Exception:
                pass
