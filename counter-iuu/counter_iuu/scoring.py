"""Behavioural scoring (Layer C): turn positions/events into explainable flags.

Given a vessel's movement — AIS positions and/or GFW events — and a set of
sensitive zones (MPAs, closures, foreign EEZs), raise weighted, evidenced flags
and produce a risk score. Every flag carries its own evidence (what, when,
where, which zone) so a human can verify it; nothing here is a black box.

Pure standard library, no network: the detectors run on normalized data, so
they are fully unit-testable without a GFW token.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Iterable, Optional

# Severity weights
HIGH, MED, LOW = 5, 3, 1

SENSITIVE_KINDS = {"mpa", "closure", "foreign_eez"}


# ----------------------------------------------------------------------
# Geometry
# ----------------------------------------------------------------------
def point_in_bbox(lon: float, lat: float, bbox: list[float]) -> bool:
    lon_min, lat_min, lon_max, lat_max = bbox
    return lon_min <= lon <= lon_max and lat_min <= lat <= lat_max


def point_in_polygon(lon: float, lat: float, poly: list[list[float]]) -> bool:
    """Ray-casting. poly is [[lon,lat], ...] (not necessarily closed)."""
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i][0], poly[i][1]
        xj, yj = poly[j][0], poly[j][1]
        if ((yi > lat) != (yj > lat)) and (
            lon < (xj - xi) * (lat - yi) / ((yj - yi) or 1e-12) + xi
        ):
            inside = not inside
        j = i
    return inside


@dataclass
class Zone:
    name: str
    kind: str  # mpa | closure | foreign_eez | eez
    bbox: Optional[list[float]] = None          # [lon_min, lat_min, lon_max, lat_max]
    polygon: Optional[list[list[float]]] = None  # [[lon,lat], ...]
    effective: Optional[dict] = None             # {"start":"MM-DD","end":"MM-DD"} or None

    def _bounds(self) -> list[float]:
        if self.bbox:
            return self.bbox
        xs = [p[0] for p in self.polygon or []]
        ys = [p[1] for p in self.polygon or []]
        return [min(xs), min(ys), max(xs), max(ys)]

    def contains(self, lon: float, lat: float) -> bool:
        if self.polygon:
            return point_in_polygon(lon, lat, self.polygon)
        if self.bbox:
            return point_in_bbox(lon, lat, self.bbox)
        return False

    def near(self, lon: float, lat: float, buffer_deg: float = 0.5) -> bool:
        """Approximate proximity: inside the bounds expanded by buffer_deg."""
        b = self._bounds()
        return point_in_bbox(lon, lat, [b[0] - buffer_deg, b[1] - buffer_deg,
                                        b[2] + buffer_deg, b[3] + buffer_deg])

    def in_effect(self, when: Optional[datetime]) -> bool:
        """Closures may apply only part of the year. No period => always on."""
        if not self.effective or not when:
            return True
        start = self.effective.get("start")
        end = self.effective.get("end")
        if not start or not end:
            return True
        md = (when.month, when.day)
        s = tuple(int(x) for x in start.split("-"))
        e = tuple(int(x) for x in end.split("-"))
        if s <= e:
            return s <= md <= e
        return md >= s or md <= e  # wraps year end (e.g. 11-01 .. 02-28)


def load_zones(raw: list[dict]) -> list[Zone]:
    return [
        Zone(name=z["name"], kind=z.get("kind", "mpa"), bbox=z.get("bbox"),
             polygon=z.get("polygon"), effective=z.get("effective"))
        for z in raw
    ]


# ----------------------------------------------------------------------
# Events
# ----------------------------------------------------------------------
@dataclass
class Flag:
    code: str
    severity: int
    detail: str
    evidence: dict = field(default_factory=dict)


def _parse_ts(v: Any) -> Optional[datetime]:
    if not v:
        return None
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None


def _latlon(e: dict) -> tuple[Optional[float], Optional[float]]:
    pos = e.get("position") or {}
    lat = e.get("lat", pos.get("lat"))
    lon = e.get("lon", pos.get("lon"))
    return (lon, lat) if lon is not None and lat is not None else (None, None)


def normalize_events(raw: Iterable[dict]) -> list[dict]:
    """Lenient normalizer for GFW-ish event dicts into a flat shape."""
    out = []
    for e in raw or []:
        lon, lat = _latlon(e)
        out.append({
            "type": (e.get("type") or "").lower(),
            "start": e.get("start") or e.get("start_date") or e.get("timestamp"),
            "end": e.get("end") or e.get("end_date"),
            "lon": lon, "lat": lat,
            "meta": {k: v for k, v in e.items()
                     if k not in {"type", "start", "end", "lat", "lon", "position"}},
        })
    return out


# ----------------------------------------------------------------------
# Detectors
# ----------------------------------------------------------------------
def gaps_from_positions(positions: list[dict], min_hours: float = 24.0) -> list[dict]:
    """Derive AIS-gap events from a position track (sorted by time)."""
    pts = sorted(
        [p for p in positions if _parse_ts(p.get("ts") or p.get("timestamp"))],
        key=lambda p: _parse_ts(p.get("ts") or p.get("timestamp")),
    )
    gaps = []
    for a, b in zip(pts, pts[1:]):
        ta = _parse_ts(a.get("ts") or a.get("timestamp"))
        tb = _parse_ts(b.get("ts") or b.get("timestamp"))
        hours = (tb - ta).total_seconds() / 3600.0
        if hours >= min_hours:
            gaps.append({
                "type": "gap", "start": ta.isoformat(), "end": tb.isoformat(),
                "lat": a.get("lat"), "lon": a.get("lon"),
                "meta": {"hours": round(hours, 1),
                         "resume_lat": b.get("lat"), "resume_lon": b.get("lon")},
            })
    return gaps


def score_vessel(events: list[dict], zones: list[Zone],
                 gap_min_hours: float = 24.0) -> tuple[list[Flag], int]:
    """Run every detector over normalized events; return (flags, score)."""
    flags: list[Flag] = []
    sensitive = [z for z in zones if z.kind in SENSITIVE_KINDS]

    for e in events:
        etype = e.get("type", "")
        lon, lat = e.get("lon"), e.get("lat")
        when = _parse_ts(e.get("start"))

        # transshipment / at-sea encounter
        if etype in ("encounter", "transshipment"):
            flags.append(Flag(
                "TRANSSHIPMENT", HIGH,
                "At-sea encounter/transshipment — classic catch-laundering signal.",
                {"start": e.get("start"), "lat": lat, "lon": lon, **e.get("meta", {})},
            ))

        # fishing inside a sensitive zone
        elif etype == "fishing" and lon is not None and lat is not None:
            for z in sensitive:
                if z.contains(lon, lat) and z.in_effect(when):
                    flags.append(Flag(
                        "CLOSED_ZONE_FISHING", HIGH,
                        f"Apparent fishing inside {z.kind.upper()} '{z.name}'.",
                        {"zone": z.name, "kind": z.kind, "start": e.get("start"),
                         "lat": lat, "lon": lon},
                    ))
                    break

        # AIS gap — stronger when it starts/ends near a sensitive zone
        elif etype == "gap":
            near = None
            if lon is not None and lat is not None:
                near = next((z for z in sensitive if z.near(lon, lat)), None)
            if near:
                flags.append(Flag(
                    "AIS_GAP_NEAR_ZONE", HIGH,
                    f"AIS gap near {near.kind.upper()} '{near.name}' — possible 'going dark'.",
                    {"zone": near.name, "start": e.get("start"), "end": e.get("end"),
                     "lat": lat, "lon": lon, **e.get("meta", {})},
                ))
            else:
                flags.append(Flag(
                    "AIS_GAP", MED, "AIS gap (transponder off) above threshold.",
                    {"start": e.get("start"), "end": e.get("end"), **e.get("meta", {})},
                ))

        elif etype == "loitering":
            flags.append(Flag("LOITERING", LOW, "Loitering event.",
                              {"start": e.get("start"), "lat": lat, "lon": lon}))

    score = sum(f.severity for f in flags)
    return flags, score


def rank(scored: list[tuple[Any, list[Flag], int]]) -> list[tuple[Any, list[Flag], int]]:
    """Sort by distinct flag categories first, then raw score (desc)."""
    def key(row):
        _, flags, score = row
        return (len({f.code for f in flags}), score)
    return sorted(scored, key=key, reverse=True)
