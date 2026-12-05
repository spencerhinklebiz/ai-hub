"""LD/VJ Assistant command line.

  python -m ldvj run                    # live: open http://localhost:8765
  python -m ldvj run --demo             # no mic? feed it a synthetic track
  python -m ldvj run --demo song.wav    # ...or a real song, in real time
  python -m ldvj timecode song.wav      # write song.cues.mid + song.cues.csv
  python -m ldvj ports                  # list MIDI ports and audio inputs
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
from pathlib import Path

PROFILES = Path(__file__).resolve().parent.parent / "profiles"
# your own rig lives in profiles/my-rig.yaml: updates never ship that file, so it survives them
DEFAULT_PROFILE = PROFILES / "my-rig.yaml" if (PROFILES / "my-rig.yaml").exists() else PROFILES / "default.yaml"


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="ldvj", description="LD/VJ Assistant")
    ap.add_argument("--profile", default=str(DEFAULT_PROFILE), help="rig profile YAML")
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="live assistant with a control page")
    r.add_argument("--mode", default="headliner", choices=["opener", "headliner", "copilot", "learn", "off"])
    r.add_argument("--set-minutes", type=float, default=60)
    r.add_argument("--bpm", type=float, default=128, help="tempo to expect (helps with half/double-time)")
    r.add_argument("--link", default="off", choices=["off", "follow", "lead"])
    r.add_argument("--meter", default=None, choices=["auto", "3", "4"], help="3/4 or 4/4 (12/8 counts as 4/4)")
    r.add_argument("--audio-device", default=None, help="part of the input device name")
    r.add_argument("--demo", nargs="?", const="synth", default=None,
                   help="feed a file (or a synthetic track) instead of the mic")
    r.add_argument("--dry-run", action="store_true", help="don't open MIDI/OSC, just log")
    r.add_argument("--port", type=int, default=None, help="web page port (stable 8765, sandbox 8766)")
    r.add_argument("--open", action="store_true", help="open the control page in the browser once it is up")
    r.add_argument("--host", default="127.0.0.1", help="0.0.0.0 to drive it from a tablet on the same network")

    t = sub.add_parser("timecode", help="analyse a song and write its cues")
    t.add_argument("file")
    t.add_argument("--mode", default="headliner", choices=["opener", "headliner"])
    t.add_argument("--intensity", type=int, default=5, help="biggest drop size, 1-5")
    t.add_argument("--bpm", type=float, default=None, help="skip tempo detection")
    t.add_argument("--downbeat", type=float, default=None,
                   help="seconds into the file where a phrase starts (fixes a wrong ONE)")
    t.add_argument("--out", default=None, help="output folder (default: next to the song)")
    t.add_argument("--meter", default="auto", choices=["auto", "3", "4"])

    sub.add_parser("ports", help="list MIDI and audio devices")

    rp = sub.add_parser("replay", help="play a recorded set back through the analysis and compare with your corrections")
    rp.add_argument("folder", help="a recordings/<date_time> folder (or an audio file)")
    rp.add_argument("--bpm", type=float, default=128)
    rp.add_argument("--json", action="store_true", help="print the full report as JSON")

    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    from .profile import load_profile
    profile = load_profile(args.profile)

    if args.cmd == "run":
        from aiohttp import web

        from .engine import Engine
        from .server import make_app
        engine = Engine(profile, mode=args.mode, dry_run=args.dry_run, link_mode=args.link,
                        set_minutes=args.set_minutes, center_bpm=args.bpm,
                        audio_device=args.audio_device, demo=args.demo, meter=args.meter,
                        profile_path=args.profile)
        from . import updater
        port = args.port or updater.default_port()
        edition = "" if updater.channel() == "stable" else f" ({updater.channel()})"
        url = f"http://localhost:{port}"
        print(f"\n  LD/VJ Assistant{edition}: open {url}\n")
        app = make_app(engine)
        if args.open:
            async def open_page(_):
                import webbrowser
                asyncio.get_running_loop().call_later(1.0, webbrowser.open, url)
            app.on_startup.append(open_page)
        web.run_app(app, host=args.host, port=port, print=None)

    elif args.cmd == "timecode":
        from .timecoder import timecode_file
        res, mid, csvp = timecode_file(args.file, profile, out_dir=args.out, mode=args.mode,
                                       intensity=args.intensity, bpm=args.bpm,
                                       first_downbeat=args.downbeat,
                                       meter=int(args.meter) if args.meter != "auto" else "auto")
        print(f"{res.bpm:.2f} BPM, first downbeat at {res.first_downbeat_time:.3f}s")
        for b, s in res.sections:
            print(f"  bar {b + 1:>4}  {s}")
        print(f"{len(res.acts)} cue actions\n  {mid}\n  {csvp}")

    elif args.cmd == "replay":
        from .recorder import replay
        rep = replay(args.folder, args.bpm)
        if args.json:
            print(json.dumps(rep, indent=2))
        else:
            print(f"{rep['seconds']} s, ended at {rep['bpm_end']} BPM")
            for x in rep["timeline"]:
                print(f"  {x['t']:8.1f}  {x['event']:<12} {x['detail']}")
            if rep["corrections"]:
                print("your corrections, and where the replayed analysis stood at that moment:")
                for c in rep["corrections"]:
                    print(f"  {c['t']:8.1f}  {c['you']:<12} you saw {c['you_saw']}  replay {c['replay_pos']} "
                          f"({c['replay_beat_offset_ms']:+} ms, {c['replay_section']}, {c['replay_bpm']} BPM)")
                print("  totals:", rep["summary"])

    elif args.cmd == "ports":
        from .outputs import list_midi_ports
        print(json.dumps(list_midi_ports(), indent=2))
        try:
            import sounddevice as sd
            print(sd.query_devices())
        except Exception as e:
            print(f"audio: {e}")


if __name__ == "__main__":
    main()
