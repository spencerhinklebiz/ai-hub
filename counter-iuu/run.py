#!/usr/bin/env python3
"""CLI for the counter-IUU vessel pipeline.

    python run.py build                 # WCPFC, uses GFW only if GFW_API_TOKEN set
    python run.py build --no-gfw        # blacklist + ownership only
    python run.py build --days 180      # GFW look-back window

Outputs are written to build/.
"""
import argparse
import json

from counter_iuu.pipeline import run


def main() -> None:
    ap = argparse.ArgumentParser(description="Counter-IUU vessel pipeline")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="build the vessel watchlist")
    b.add_argument("--region", default="WCPFC")
    b.add_argument("--no-gfw", action="store_true", help="skip Global Fishing Watch")
    b.add_argument("--days", type=int, default=90, help="GFW event look-back (days)")
    b.add_argument("--demo-events", action="store_true",
                   help="score SYNTHETIC demo events to show the engine (not real data)")
    args = ap.parse_args()

    if args.cmd == "build":
        summary = run(region=args.region, with_gfw=not args.no_gfw, days=args.days,
                      demo_events=args.demo_events)
        print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
