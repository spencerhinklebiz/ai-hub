# Counter-IUU Fishing — Vessel Intelligence Pipeline

A starter pipeline for building a **defensible watchlist and evidence package**
of vessels engaged in illegal, unreported and unregulated (IUU) fishing, for
referral to enforcement bodies (RFMOs, flag states, INTERPOL NCBs, prosecutors).

Scoped to **WCPFC** (Western & Central Pacific) first.

> **Scope & ethics.** This project only *collects, resolves and organizes
> information from authoritative public sources*. It does **not** touch, probe,
> or interfere with any vessel, network, or system — that would be unlawful,
> dangerous at sea, and would taint evidence. Effective "disruption" here is
> economic/legal: port denial, market/catch denial, flag-state & RFMO referral,
> INTERPOL action. See the companion briefing artifact for the full operating
> concept.

## What it does

| Layer | Question | Status in this starter |
|-------|----------|------------------------|
| **A — Blacklists** | Who is already IUU-listed? | ✅ working (WCPFC seed; drop-in CSV for authoritative fields) |
| **Ownership** | Who controls the vessels? | ✅ interfaces + publish/protect split; enrichment stubbed pending credentials |
| **B — Positions** | Where are they? | ⏳ Global Fishing Watch, activates when `GFW_API_TOKEN` is set |
| **C — Behaviour** | Which act like offenders? | ✅ scoring engine built + unit-tested; needs GFW events (token) for live data |

## Run it

No dependencies beyond Python 3.10+ (standard library only) for the blacklist +
ownership layers:

```bash
cd counter-iuu
python3 run.py build --no-gfw          # blacklist + ownership only (no token)
python3 run.py build                   # also runs GFW if GFW_API_TOKEN is set
python3 run.py build --days 180        # GFW event look-back window
python3 run.py build --demo-events     # score SYNTHETIC demo events to see the engine
python3 -m unittest discover -t . -s tests -v   # run the scoring tests
```

Outputs land in `build/`:

- `wcpfc_vessels.json` / `.csv` — full normalized, de-duplicated vessel table
- `public_network_report.csv` — **publishable**: vessel + company/entity ownership only
- `restricted_annex.csv` — **restricted**: individual identities, enforcement-only
- `watchlist_ranked.csv` — vessels ranked by behavioural risk (Layer C)
- `watchlist_evidence.json` — the evidenced flags behind each ranked vessel
- `summary.json` — run summary

## Behavioural scoring (Layer C)

`counter_iuu/scoring.py` turns movement into weighted, **evidenced** flags:

- `TRANSSHIPMENT` — at-sea encounter/transshipment (catch laundering)
- `CLOSED_ZONE_FISHING` — apparent fishing inside an MPA / closure / foreign EEZ
- `AIS_GAP_NEAR_ZONE` / `AIS_GAP` — transponder "going dark" (worse near a sensitive zone)
- `LOITERING`

Zones are config, not code: see `data/zones_example.json` (bbox or polygon, optional
seasonal window). **These are illustrative placeholders** — replace with authoritative
boundaries (Marine Regions for EEZs, Protected Planet for MPAs, the RFMO for closures).
Every flag carries its own evidence (time, location, zone) so a human can verify it.

> **Synthetic-data guardrail.** `data/demo_events.json` is invented, for demonstration
> only, and loads *only* with `--demo-events`. A normal run pulls events solely from GFW;
> with no token it produces **zero** flags rather than anything fabricated.

## The publish-vs-protect rule (enforced in code)

`counter_iuu/ownership.py :: split_for_publication()` is the gate on every
outbound product:

- **Companies / beneficial-owner entities / flag enablers → publishable.**
  Corporate accountability is the point; transparency creates the pressure.
- **Named individuals (owners/masters) → evidence package to enforcement.**
  Not public naming — defamation, evidence integrity, and safety.
- **Crew → protected.** Crew in IUU fisheries are overwhelmingly potential
  trafficking victims. Their data goes only to labour investigators.

The public report **cannot** contain an individual's name by construction —
individuals live only in the restricted annex, keyed back to the vessel.

## Data honesty

The bundled `data/wcpfc_iuu_2026.json` is a **minimal seed**: the four vessels
on the WCPFC 2026 IUU list (NEPTUNE, FU LIEN No.1, YU FONG 168, KUDA LAUT 03),
effective 2026-02-03, recommended by TCC22 to carry into 2027.

- **IMO/MMSI are left `null`** — they are not published in the sources consulted.
  They are *not* invented. Populate them from the official WCPFC list.
- **Flags** are provisional (secondary RPOA-IUU table) and flagged as such; verify
  against the official WCPFC list.

To load authoritative fields, export the official list and ingest it:

```python
from counter_iuu.sources.wcpfc import WCPFCSource
vessels = WCPFCSource.from_csv("official_wcpfc_list.csv")
```

## Sources

- WCPFC IUU list — <https://meetings.wcpfc.int/> (search "IUU Vessel List")
- Combined IUU list — <https://www.iuu-vessels.org/>
- Global Fishing Watch API — <https://globalfishingwatch.org/our-apis/>
- Equasis — <https://www.equasis.org/> · IMO GISIS — <https://gisis.imo.org/>
- Ownership network analysis — C4ADS, Trygg Mat Tracking, Pew

## Next

1. Get a free (non-commercial) GFW API token → set `GFW_API_TOKEN` → Layers B+C activate.
2. Replace the seed with the official WCPFC export for authoritative identity fields.
3. Wire real ownership enrichment (Equasis/GISIS/registries) behind the existing interfaces.
4. ~~Behavioural scoring~~ ✅ done (`scoring.py`). Next: load **real** MPA/EEZ/closure
   boundaries in place of the example zones.
5. Expand to other RFMOs (ICCAT, CCAMLR, IOTC) by adding sources under `counter_iuu/sources/`.
