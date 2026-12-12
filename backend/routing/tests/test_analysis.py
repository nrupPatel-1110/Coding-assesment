from datetime import datetime, timedelta, timezone

from django.test import SimpleTestCase

from routing.services.analysis import analyze_route
from routing.services.geometry import METERS_PER_MILE
from routing.services.recommendation import rank_routes
from routing.services.risk import RiskLevel

from .fakes import FakeWeather, straight_route

DEPART = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)


def analyse(route, weather, *, load=20_000, interval=25, rid="r1", depart=DEPART):
    return analyze_route(rid, rid, route, depart, load, interval, weather)


class CheckpointTests(SimpleTestCase):
    def test_checkpoints_every_interval_with_destination(self):
        route = straight_route()  # ~212 miles
        a = analyse(route, FakeWeather(), interval=50)
        miles = [round(c.mile) for c in a.checkpoints]
        self.assertEqual(miles[0], 0)
        self.assertEqual(miles[1:4], [50, 100, 150])
        self.assertAlmostEqual(a.checkpoints[-1].mile, route.distance_m / METERS_PER_MILE, delta=0.5)

    def test_etas_follow_travel_time_profile(self):
        a = analyse(straight_route(hours=4), FakeWeather(), interval=25)
        self.assertEqual(a.checkpoints[0].eta, DEPART)
        self.assertEqual(a.checkpoints[-1].eta, DEPART + timedelta(hours=4))
        mid = a.checkpoints[len(a.checkpoints) // 2]
        self.assertAlmostEqual((mid.eta - DEPART).total_seconds() / 3600, 4 * mid.mile / a.distance_miles, delta=0.01)

    def test_weather_is_sampled_at_eta_not_departure(self):
        # A storm that only exists from 14:00 UTC onward should affect the late part of the trip only.
        storm_start = DEPART + timedelta(hours=2)
        wx = FakeWeather(wind=lambda p, t: 40.0 if t >= storm_start else 5.0)
        a = analyse(straight_route(hours=4), wx, load=10_000, interval=25)
        early, late = a.checkpoints[0], a.checkpoints[-1]
        self.assertEqual(early.assessment.level, RiskLevel.LOW)
        self.assertEqual(late.assessment.level, RiskLevel.HIGH)  # 40 mph, light load
        # ...and the first affected checkpoint is the one whose ETA crosses the storm start
        first_bad = next(c for c in a.checkpoints if c.assessment.level >= RiskLevel.HIGH)
        self.assertGreaterEqual(first_bad.eta, storm_start - timedelta(minutes=30))

    def test_weather_is_sampled_by_location(self):
        # Wind only strong east of -88: second half of the route.
        wx = FakeWeather(wind=lambda p, t: 36.0 if p[1] > -88 else 5.0)
        a = analyse(straight_route(), wx, load=10_000)
        levels = [c.assessment.level for c in a.checkpoints]
        self.assertEqual(levels[0], RiskLevel.LOW)
        self.assertEqual(levels[-1], RiskLevel.HIGH)

    def test_load_weight_changes_outcome(self):
        wx = FakeWeather(wind=lambda p, t: 40.0)
        light = analyse(straight_route(), wx, load=10_000)
        heavy = analyse(straight_route(), wx, load=50_000)
        self.assertEqual(light.max_level, RiskLevel.HIGH)
        self.assertEqual(heavy.max_level, RiskLevel.SEVERE)


class MileageTests(SimpleTestCase):
    def test_miles_by_level_sum_to_route_length(self):
        wx = FakeWeather(wind=lambda p, t: 30.0 if p[1] > -88 else 5.0)
        a = analyse(straight_route(), wx)
        self.assertAlmostEqual(sum(a.miles_by_level.values()), a.distance_miles, places=3)

    def test_uniform_weather_puts_all_miles_in_one_level(self):
        a = analyse(straight_route(), FakeWeather(wind=lambda p, t: 40.0), load=10_000)
        self.assertAlmostEqual(a.miles_by_level[RiskLevel.HIGH], a.distance_miles, places=3)
        self.assertAlmostEqual(a.avg_risk, 2.0, places=3)

    def test_segments_merge_neighbours_and_cover_route(self):
        wx = FakeWeather(wind=lambda p, t: 40.0 if p[1] > -88 else 5.0)
        a = analyse(straight_route(), wx, load=10_000)
        self.assertEqual([lvl for lvl, _ in a.segments], [RiskLevel.LOW, RiskLevel.HIGH])
        self.assertEqual(a.segments[0][1][0], a.route.coords[0])
        self.assertEqual(a.segments[-1][1][-1], a.route.coords[-1])


class RankingTests(SimpleTestCase):
    """Preference order: no-travel miles, severe miles, high miles, average risk, duration."""

    def _route(self, rid, *, wind, hours, lat=40.0):
        wx = FakeWeather(wind=wind)
        return analyse(straight_route((lat, -90.0), (lat, -86.0), hours=hours), wx, load=10_000, rid=rid)

    def test_fewest_severe_miles_beats_speed(self):
        fast_severe = self._route("fast", wind=lambda p, t: 46.0, hours=3)
        slow_safe = self._route("slow", wind=lambda p, t: 5.0, hours=6)
        ranked = rank_routes([fast_severe, slow_safe])
        self.assertEqual(ranked[0].route_id, "slow")
        self.assertTrue(ranked[0].recommended)
        self.assertEqual([r.rank for r in ranked], [1, 2])

    def test_fewest_high_miles_when_severe_equal(self):
        high = self._route("high", wind=lambda p, t: 40.0, hours=3)
        moderate = self._route("moderate", wind=lambda p, t: 30.0, hours=5)
        self.assertEqual(rank_routes([high, moderate])[0].route_id, "moderate")

    def test_lowest_average_risk_when_severe_and_high_equal(self):
        calm = self._route("calm", wind=lambda p, t: 5.0, hours=5)
        breezy = self._route("breezy", wind=lambda p, t: 28.0, hours=3)
        self.assertEqual(rank_routes([breezy, calm])[0].route_id, "calm")

    def test_shortest_time_is_final_tiebreaker(self):
        a = self._route("a", wind=lambda p, t: 5.0, hours=5)
        b = self._route("b", wind=lambda p, t: 5.0, hours=4)
        ranked = rank_routes([a, b])
        self.assertEqual(ranked[0].route_id, "b")
        self.assertIn("quickest", ranked[0].reason)

    def test_no_travel_route_never_wins_over_one_without(self):
        blocked = self._route("blocked", wind=lambda p, t: 60.0, hours=2)
        severe = self._route("severe", wind=lambda p, t: 46.0, hours=6)
        ranked = rank_routes([blocked, severe])
        self.assertEqual(ranked[0].route_id, "severe")

    def test_reason_mentions_slower_trade_off(self):
        fast_severe = self._route("fast", wind=lambda p, t: 46.0, hours=3)
        slow_safe = self._route("slow", wind=lambda p, t: 5.0, hours=6)
        best = rank_routes([fast_severe, slow_safe])[0]
        self.assertIn("Severe miles", best.reason)
        self.assertIn("longer than the fastest route", best.reason)

    def test_warns_when_every_route_has_no_travel_conditions(self):
        a = self._route("a", wind=lambda p, t: 60.0, hours=3)
        b = self._route("b", wind=lambda p, t: 60.0, hours=4)
        self.assertIn("No-Travel", rank_routes([a, b])[0].reason)
