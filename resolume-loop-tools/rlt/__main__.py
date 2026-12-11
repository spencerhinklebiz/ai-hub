"""Command line: python -m rlt {loop, watch, early, probe} ..."""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import __version__, media

DEFAULT_HOME = Path.home() / "Movies" / "Loop Maker"


def _settings(a):
    from .loopmaker import Settings
    return Settings(codec=a.codec, blend=a.blend, fade=a.fade, max_fade=a.max_fade,
                    min_length=a.min_length, preview=not a.no_preview)


def _notify(msg: str) -> None:
    if sys.platform == "darwin":
        subprocess.run(["osascript", "-e", f'display notification "{msg}" with title "Loop Maker"'],
                       capture_output=True)


def cmd_loop(a) -> int:
    from .loopmaker import make_loop
    media.ensure_codec(a.codec)
    out = Path(a.out) if a.out else None
    bad = 0
    for f in a.files:
        src = Path(f)
        files = sorted(p for p in src.iterdir() if p.suffix.lower() in media.VIDEO_EXTS) if src.is_dir() else [src]
        for p in files:
            print(f"{p.name}")
            try:
                make_loop(p, out or p.parent / "Loops", _settings(a))
            except Exception as e:  # keep going through a batch
                bad += 1
                print(f"  failed: {e}")
    return 1 if bad else 0


def cmd_watch(a) -> int:
    from .loopmaker import make_loop
    media.ensure_codec(a.codec)
    home = Path(a.folder)
    inbox, out, done, failed = home / "Drop clips here", home / "Loops", home / "Originals", home / "Failed"
    for d in (inbox, out, done, failed):
        d.mkdir(parents=True, exist_ok=True)
    print(f"Loop Maker {__version__}: drop clips into\n  {inbox}\nLoops appear in\n  {out}\n"
          f"(codec {a.codec}, blend {a.blend}). Leave this window open; Ctrl+C to stop.")
    if sys.platform == "darwin" and not a.no_open:
        subprocess.run(["open", str(home)])
    sizes: dict[Path, int] = {}
    while True:
        for p in sorted(inbox.iterdir()):
            if p.name.startswith(".") or p.suffix.lower() not in media.VIDEO_EXTS:
                continue
            size = p.stat().st_size
            if not a.once and sizes.get(p) != size:   # still copying in: wait until the size holds
                sizes[p] = size
                continue
            sizes.pop(p, None)
            print(f"\n{p.name}")
            try:
                r = make_loop(p, out, _settings(a))
                shutil.move(str(p), str(done / p.name))
                _notify(f"{r.output.name} is ready")
            except Exception as e:
                print(f"  failed: {e}")
                shutil.move(str(p), str(failed / p.name))
                _notify(f"{p.name} failed: {e}")
        if a.once:
            return 0
        time.sleep(2.0)


def cmd_early(a) -> int:
    from .preroll import Config, Resolume, Watcher
    api = Resolume(a.host, a.port, a.osc_port)
    layers = [int(x) for x in a.layers.split(",")] if a.layers else None
    cfg = Config(layers=layers, margin=a.margin, fade=a.fade, fallback_action=a.action, dry_run=a.dry_run)
    print(f"Autopilot Early {__version__}: Resolume at {a.host}:{a.port}"
          + (" (dry run: nothing is triggered)" if a.dry_run else ""))
    try:
        Watcher(api, cfg).run()
    except KeyboardInterrupt:
        pass
    return 0


def cmd_probe(a) -> int:
    import json
    from .preroll import Resolume, probe
    api = Resolume(a.host, a.port)
    try:
        print(probe(api))
        if a.save:
            Path(a.save).write_text(json.dumps(api.composition(), indent=1))
            print(f"\nfull composition saved to {a.save}")
    except Exception as e:
        print(f"can't read Resolume at {a.host}:{a.port}: {e}\nTurn on Preferences > Webserver in Arena.")
        return 1
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="rlt", description="Resolume loop tools")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def loop_opts(p):
        p.add_argument("--codec", choices=sorted(media.CODECS), default="dxv")
        p.add_argument("--blend", choices=["auto", "dissolve", "morph"], default="auto")
        p.add_argument("--fade", type=float, help="blend length in seconds (default: chosen per clip)")
        p.add_argument("--max-fade", type=float, default=2.0)
        p.add_argument("--min-length", type=float, help="shortest loop in seconds (default: half the clip)")
        p.add_argument("--no-preview", action="store_true")

    p = sub.add_parser("loop", help="make loops from files or folders")
    p.add_argument("files", nargs="+")
    p.add_argument("--out", help="output folder (default: a Loops folder beside each source)")
    loop_opts(p)
    p.set_defaults(fn=cmd_loop)

    p = sub.add_parser("watch", help="watch a drop folder and loop whatever lands in it")
    p.add_argument("--folder", default=str(DEFAULT_HOME))
    p.add_argument("--once", action="store_true", help="process what's there and stop")
    p.add_argument("--no-open", action="store_true")
    loop_opts(p)
    p.set_defaults(fn=cmd_watch)

    p = sub.add_parser("early", help="start Autopilot moves early by the layer's fade time")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--osc-port", type=int, default=7000)
    p.add_argument("--layers", help="comma-separated layer numbers (default: all)")
    p.add_argument("--margin", type=float, default=0.12, help="extra seconds of lead (default 0.12)")
    p.add_argument("--fade", type=float, help="use this fade time instead of the layer's")
    p.add_argument("--action", choices=["next", "previous", "random", "first", "last"],
                   help="Autopilot move for layers where Resolume doesn't report one")
    p.add_argument("--dry-run", action="store_true", help="log what would fire without triggering")
    p.set_defaults(fn=cmd_early)

    p = sub.add_parser("probe", help="show what Resolume's webserver reports")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--save", help="also save the full composition JSON to this file")
    p.set_defaults(fn=cmd_probe)

    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
