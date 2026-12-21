"""Unit tests for the behavioural scoring engine. Run: python3 -m unittest -v

No network, no token — synthetic data only.
"""
import unittest

from counter_iuu.scoring import (
    Zone, Flag, point_in_polygon, point_in_bbox,
    normalize_events, gaps_from_positions, score_vessel, rank,
)

SQUARE = [[-1.0, -1.0], [1.0, -1.0], [1.0, 1.0], [-1.0, 1.0]]


class Geometry(unittest.TestCase):
    def test_point_in_polygon(self):
        self.assertTrue(point_in_polygon(0.0, 0.0, SQUARE))
        self.assertFalse(point_in_polygon(5.0, 5.0, SQUARE))

    def test_point_in_bbox(self):
        self.assertTrue(point_in_bbox(0.5, 0.5, [0, 0, 1, 1]))
        self.assertFalse(point_in_bbox(2, 2, [0, 0, 1, 1]))

    def test_zone_near_buffer(self):
        z = Zone("z", "mpa", polygon=SQUARE)
        self.assertFalse(z.contains(1.4, 1.4))
        self.assertTrue(z.near(1.4, 1.4, buffer_deg=0.5))

    def test_closure_effective_window_wraps_year(self):
        z = Zone("c", "closure", bbox=[0, 0, 1, 1],
                 effective={"start": "11-01", "end": "02-28"})
        from datetime import datetime
        self.assertTrue(z.in_effect(datetime(2026, 12, 15)))   # inside
        self.assertTrue(z.in_effect(datetime(2026, 1, 15)))    # wraps into Jan
        self.assertFalse(z.in_effect(datetime(2026, 6, 15)))   # outside


class Detectors(unittest.TestCase):
    def setUp(self):
        self.zones = [Zone("MPA", "mpa", polygon=SQUARE)]

    def test_transshipment_flag(self):
        ev = normalize_events([{"type": "encounter", "start": "2026-11-01T00:00:00Z",
                                "lat": 10, "lon": 10}])
        flags, score = score_vessel(ev, self.zones)
        self.assertEqual([f.code for f in flags], ["TRANSSHIPMENT"])
        self.assertEqual(score, 5)

    def test_closed_zone_fishing(self):
        ev = normalize_events([{"type": "fishing", "start": "2026-11-01T00:00:00Z",
                                "lat": 0.5, "lon": 0.5}])
        flags, _ = score_vessel(ev, self.zones)
        self.assertEqual([f.code for f in flags], ["CLOSED_ZONE_FISHING"])

    def test_fishing_outside_zone_no_flag(self):
        ev = normalize_events([{"type": "fishing", "start": "2026-11-01T00:00:00Z",
                                "lat": 9, "lon": 9}])
        flags, score = score_vessel(ev, self.zones)
        self.assertEqual(flags, [])
        self.assertEqual(score, 0)

    def test_gap_near_zone_is_high(self):
        ev = normalize_events([{"type": "gap", "start": "2026-11-01T00:00:00Z",
                                "end": "2026-11-02T18:00:00Z", "lat": 1.2, "lon": 1.2}])
        flags, _ = score_vessel(ev, self.zones)
        self.assertEqual([f.code for f in flags], ["AIS_GAP_NEAR_ZONE"])

    def test_gap_far_from_zone_is_med(self):
        ev = normalize_events([{"type": "gap", "start": "2026-11-01T00:00:00Z",
                                "end": "2026-11-02T18:00:00Z", "lat": 40, "lon": 40}])
        flags, _ = score_vessel(ev, self.zones)
        self.assertEqual([f.code for f in flags], ["AIS_GAP"])

    def test_gaps_from_positions(self):
        pts = [
            {"ts": "2026-11-01T00:00:00Z", "lat": 0.9, "lon": 0.9},
            {"ts": "2026-11-02T18:00:00Z", "lat": 2.0, "lon": 2.0},   # 42h gap
            {"ts": "2026-11-02T20:00:00Z", "lat": 2.1, "lon": 2.1},   # 2h, no gap
        ]
        gaps = gaps_from_positions(pts, min_hours=24)
        self.assertEqual(len(gaps), 1)
        self.assertEqual(gaps[0]["type"], "gap")


class Ranking(unittest.TestCase):
    def test_rank_by_categories_then_score(self):
        zones = [Zone("MPA", "mpa", polygon=SQUARE)]
        many = normalize_events([
            {"type": "encounter", "start": "2026-11-01T00:00:00Z", "lat": 10, "lon": 10},
            {"type": "fishing", "start": "2026-11-02T00:00:00Z", "lat": 0.5, "lon": 0.5},
        ])
        one = normalize_events([
            {"type": "encounter", "start": "2026-11-01T00:00:00Z", "lat": 10, "lon": 10},
        ])
        fa, sa = score_vessel(many, zones)
        fb, sb = score_vessel(one, zones)
        ranked = rank([("B", fb, sb), ("A", fa, sa)])
        self.assertEqual([r[0] for r in ranked], ["A", "B"])


if __name__ == "__main__":
    unittest.main()
