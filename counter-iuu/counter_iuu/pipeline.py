"""Orchestration: load -> normalize -> dedupe -> enrich -> score -> split -> emit.

Runs end-to-end on the blacklist + ownership layers with no network and no
token. Behavioural scoring (Layer C) runs whenever movement events are present:
from Global Fishing Watch if GFW_API_TOKEN is set, or from the synthetic demo
fixture when --demo-events is passed (clearly labelled, never real). Outputs
land in build/.
"""
from __future__ import annotations

import csv
import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Optional

from .gfw import GFWClient, GFWNotConfigured
from .model import Vessel, dedupe, normalize_name
from .ownership import enrich_ownership, split_for_publication, PUBLIC_WARNING, RESTRICTED_WARNING
from .scoring import load_zones, normalize_events, score_vessel, rank, Flag
from .sources.wcpfc import WCPFCSource

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
DATA = ROOT / "data"


def _write_csv(path: Path, rows: list[dict], banner: Optional[str] = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        if banner:
            fh.write(f"# {banner}\n")
        if not rows:
            fh.write("# (no rows)\n")
            return
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def _load_zones() -> list:
    try:
        raw = json.loads((DATA / "zones_example.json").read_text())
        return load_zones(raw.get("zones", []))
    except (OSError, ValueError):
        return []


def _demo_events() -> dict[str, list[dict]]:
    try:
        raw = json.loads((DATA / "demo_events.json").read_text())
        return {normalize_name(k): v for k, v in raw.get("by_vessel_name", {}).items()}
    except (OSError, ValueError):
        return {}


def run(region: str = "WCPFC", with_gfw: bool = True, days: int = 90,
        demo_events: bool = False) -> dict[str, Any]:
    # Layer A — blacklist
    vessels: list[Vessel] = WCPFCSource().load()
    vessels = dedupe(vessels)

    # Ownership — company-level enrichment (stubs until credentials wired)
    vessels = enrich_ownership(vessels)

    zones = _load_zones()
    demo = _demo_events() if demo_events else {}

    # Layers B + C — movement events, then behavioural scoring
    gfw = GFWClient()
    gfw_status = "disabled (no GFW_API_TOKEN)"
    evidence: dict[str, list[Flag]] = {}

    use_gfw = with_gfw and gfw.enabled and not demo_events
    if use_gfw:
        end = date.today()
        start = end - timedelta(days=days)
        datasets = [
            "public-global-fishing-events:latest",
            "public-global-encounters-events:latest",
        ]
        resolved = 0
        try:
            for v in vessels:
                match = gfw.resolve_vessel(v)
                if not match:
                    continue
                resolved += 1
                vid = match.get("id") or match.get("vesselId")
                v.provenance["gfw"] = f"resolved id={vid}"
                raw = gfw.events(vid, datasets, start.isoformat(), end.isoformat())
                _apply_scoring(v, normalize_events(raw), zones, evidence)
            gfw_status = f"enabled — {resolved}/{len(vessels)} resolved"
        except GFWNotConfigured as e:
            gfw_status = f"disabled ({e})"
        except Exception as e:  # network/endpoint drift — keep the run alive
            gfw_status = f"error: {e.__class__.__name__}: {e}"
    elif demo_events:
        gfw_status = "DEMO — synthetic events, not real observations"
        for v in vessels:
            ev = demo.get(normalize_name(v.name))
            if ev:
                v.provenance["events"] = "DEMO synthetic events (data/demo_events.json) — NOT real"
                _apply_scoring(v, normalize_events(ev), zones, evidence)

    # Emit full normalized table
    full_rows = [v.to_row() for v in vessels]
    _write_csv(BUILD / f"{region.lower()}_vessels.csv", full_rows)
    (BUILD / f"{region.lower()}_vessels.json").write_text(
        json.dumps(full_rows, indent=2, ensure_ascii=False)
    )

    # Ranked watchlist (behavioural)
    scored = [(v, evidence.get(v.identity_key(), []), v.risk_score) for v in vessels]
    ranked = rank(scored)
    watch_banner = ("DEMO — synthetic events, NOT real findings" if demo_events
                    else "Behavioural watchlist (needs GFW events; zeros mean no events pulled)")
    _write_csv(BUILD / "watchlist_ranked.csv", [{
        "rank": i + 1, "name": v.name, "flag": v.flag or "", "risk_score": sc,
        "categories": len({f.code for f in fl}), "flags": ";".join(v.flags),
    } for i, (v, fl, sc) in enumerate(ranked)], banner=watch_banner)
    (BUILD / "watchlist_evidence.json").write_text(json.dumps({
        v.name: [{"code": f.code, "severity": f.severity, "detail": f.detail,
                  "evidence": f.evidence} for f in fl]
        for v, fl, sc in ranked if fl
    }, indent=2, ensure_ascii=False))

    # Split into publishable vs restricted
    public, restricted = split_for_publication(vessels)
    _write_csv(BUILD / "public_network_report.csv", public, banner=PUBLIC_WARNING)
    _write_csv(BUILD / "restricted_annex.csv", restricted, banner=RESTRICTED_WARNING)

    summary = {
        "region": region,
        "vessels": len(vessels),
        "publishable_rows": len(public),
        "restricted_rows": len(restricted),
        "zones_loaded": len(zones),
        "flagged_vessels": sum(1 for v in vessels if v.flags),
        "gfw": gfw_status,
        "outputs": sorted(str(p.relative_to(ROOT)) for p in BUILD.glob("*")),
    }
    (BUILD / "summary.json").write_text(json.dumps(summary, indent=2))
    return summary


def _apply_scoring(v: Vessel, events: list[dict], zones: list, evidence: dict) -> None:
    flags, sc = score_vessel(events, zones)
    v.risk_score = sc
    v.flags = sorted({f.code for f in flags})
    evidence[v.identity_key()] = flags
