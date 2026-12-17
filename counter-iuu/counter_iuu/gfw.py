"""Global Fishing Watch client (Layers B + C). Token-gated.

GFW's API is free for NON-COMMERCIAL use and requires a registered token:
    https://globalfishingwatch.org/our-apis/

Set the token in the environment before use:
    export GFW_API_TOKEN="..."

This client is intentionally inert until a token is present: no token -> every
call raises, so the pipeline degrades to the blacklist + ownership layers
rather than silently returning nothing. The endpoint paths below follow the v3
API shape and should be verified against the current docs when you wire a token
(GFW has been migrating datasets, so versions move).
"""
from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from typing import Any, Optional

from .model import Vessel

BASE = "https://gateway.api.globalfishingwatch.org/v3"


class GFWNotConfigured(RuntimeError):
    pass


class GFWClient:
    def __init__(self, token: Optional[str] = None, timeout: int = 30):
        self.token = token or os.environ.get("GFW_API_TOKEN")
        self.timeout = timeout

    @property
    def enabled(self) -> bool:
        return bool(self.token)

    def _get(self, path: str, params: dict[str, Any]) -> dict:
        if not self.token:
            raise GFWNotConfigured(
                "No GFW_API_TOKEN set. Register (free, non-commercial) at "
                "https://globalfishingwatch.org/our-apis/ and export GFW_API_TOKEN."
            )
        url = f"{BASE}{path}?{urllib.parse.urlencode(params, doseq=True)}"
        req = urllib.request.Request(url, headers={
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/json",
        })
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:  # noqa: S310
            return json.loads(resp.read().decode())

    # --- identity: resolve a blacklist vessel to a GFW vessel id ---
    def resolve_vessel(self, vessel: Vessel) -> Optional[dict]:
        """Search GFW's vessel-identity registry. Prefer IMO, then MMSI, then name.

        NOTE: verify the exact endpoint/params against current GFW v3 docs.
        """
        query = vessel.imo or vessel.mmsi or vessel.name
        if not query:
            return None
        data = self._get("/vessels/search", {
            "query": query,
            "datasets[0]": "public-global-vessel-identity:latest",
            "limit": 5,
        })
        entries = data.get("entries") or []
        return entries[0] if entries else None

    # --- behaviour: positions + events for a resolved vessel ---
    def events(self, gfw_vessel_id: str, datasets: list[str], start: str, end: str) -> list[dict]:
        """Fishing, port-visit, encounter and transshipment events.

        GFW data lags real time by ~72-96h — treat as near-real-time, not live.
        """
        data = self._get("/events", {
            "vessels[0]": gfw_vessel_id,
            "datasets": datasets,
            "start-date": start,
            "end-date": end,
            "limit": 1000,
        })
        return data.get("entries") or []
