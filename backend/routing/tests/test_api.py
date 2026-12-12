import json
from datetime import timedelta
from unittest.mock import patch

from django.core.cache import cache
from django.test import SimpleTestCase
from django.utils import timezone

from routing.services.errors import RoutingError
from routing.services.geocoding import Place
from routing.services.providers import Providers

from .fakes import FakeWeather, straight_route


class FakeGeocoder:
    PLACES = {"alpha": Place("Alpha, US", 40.0, -90.0), "bravo": Place("Bravo, US", 40.0, -86.0)}

    def search(self, query, limit=5):
        return [p for k, p in self.PLACES.items() if k in query.lower()][:limit]

    def resolve(self, query):
        from routing.services.errors import GeocodingError

        found = self.search(query, 1)
        if not found:
            raise GeocodingError(f"Couldn't find a location matching '{query}'.")
        return found[0]


class FakeRouter:
    def __init__(self, routes=None, error=None):
        self.routes_ = routes
        self.error = error

    def routes(self, origin, destination):
        if self.error:
            raise self.error
        return self.routes_ or [
            straight_route(hours=4, via="I-74"),
            straight_route((40.0, -90.0), (40.4, -86.0), hours=4.5, via="US-136"),
            straight_route((40.0, -90.0), (39.6, -86.0), hours=5, via="I-70"),
        ]


def depart_iso(hours=3):
    return (timezone.now() + timedelta(hours=hours)).replace(microsecond=0).isoformat()


class ApiTestCase(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.weather = FakeWeather()
        self.router = FakeRouter()
        providers = Providers(geocoder=FakeGeocoder(), router=self.router, weather=self.weather)
        patcher = patch("routing.services.providers.get_providers", return_value=providers)
        patcher.start()
        self.addCleanup(patcher.stop)

    def post(self, path, body):
        return self.client.post(path, data=json.dumps(body), content_type="application/json")

    def payload(self, **over):
        body = {"origin": "alpha", "destination": "bravo", "departure": depart_iso(), "load_weight_lb": 42_000, "sample_interval_miles": 25}
        body.update(over)
        return body


class AnalyzeTests(ApiTestCase):
    def test_returns_three_ranked_routes_with_checkpoints(self):
        res = self.post("/api/analyze", self.payload())
        self.assertEqual(res.status_code, 200, res.content)
        data = res.json()
        self.assertEqual(len(data["routes"]), 3)
        self.assertEqual(data["recommended_route_id"], data["routes"][0]["id"])
        self.assertEqual([r["rank"] for r in data["routes"]], [1, 2, 3])
        route = data["routes"][0]
        for key in ("checkpoints", "segments", "metrics", "summary", "eta", "distance_miles", "duration_minutes", "reason"):
            self.assertIn(key, route)
        cp = route["checkpoints"][0]
        for key in ("mile", "eta", "wind_mph", "rain_in_hr", "snow_in_hr", "level", "level_label"):
            self.assertIn(key, cp)
        self.assertGreater(len(data["corridor_points"]), 3)

    def test_accepts_picked_place_objects(self):
        body = self.payload(origin={"label": "A", "lat": 40.0, "lon": -90.0}, destination={"label": "B", "lat": 40.0, "lon": -86.0})
        self.assertEqual(self.post("/api/analyze", body).status_code, 200)

    def test_sample_interval_is_respected(self):
        counts = {}
        for interval in (10, 25, 50):
            data = self.post("/api/analyze", self.payload(sample_interval_miles=interval)).json()
            counts[interval] = len(data["routes"][0]["checkpoints"])
        self.assertGreater(counts[10], counts[25])
        self.assertGreater(counts[25], counts[50])

    def test_heavy_wind_load_rule_flows_through(self):
        self.weather.wind = lambda p, t: 40.0
        data = self.post("/api/analyze", self.payload(load_weight_lb=50_000)).json()
        self.assertEqual(data["routes"][0]["metrics"]["max_level_label"], "Severe")
        data = self.post("/api/analyze", self.payload(load_weight_lb=10_000)).json()
        self.assertEqual(data["routes"][0]["metrics"]["max_level_label"], "High")

    def test_validation_errors(self):
        for bad in (
            self.payload(load_weight_lb=-1),
            self.payload(load_weight_lb=90_000),
            self.payload(sample_interval_miles=15),
            self.payload(departure="not-a-date"),
            self.payload(departure=(timezone.now() + timedelta(days=30)).isoformat()),
            self.payload(origin=""),
        ):
            with self.subTest(bad=bad):
                res = self.post("/api/analyze", bad)
                self.assertEqual(res.status_code, 400)
                self.assertIn("error", res.json())

    def test_unknown_location_is_422(self):
        res = self.post("/api/analyze", self.payload(origin="nowhere-land"))
        self.assertEqual(res.status_code, 422)
        self.assertIn("nowhere-land", res.json()["error"])

    def test_routing_failure_is_surfaced(self):
        self.router.error = RoutingError("No drivable route found between those locations.")
        res = self.post("/api/analyze", self.payload())
        self.assertEqual(res.status_code, 502)
        self.assertIn("No drivable route", res.json()["error"])


class HeatmapTests(ApiTestCase):
    def test_returns_49_hourly_values_per_point(self):
        body = {"points": [[40.0, -89.0], [40.0, -87.0]], "start": depart_iso(), "load_weight_lb": 42_000}
        res = self.post("/api/heatmap", body)
        self.assertEqual(res.status_code, 200, res.content)
        data = res.json()
        self.assertEqual(data["hours"], 48)
        self.assertEqual(len(data["points"]), 2)
        for key in ("score", "level", "wind", "rain", "snow"):
            self.assertEqual(len(data["points"][0][key]), 49)

    def test_heatmap_reflects_forecast_changes_over_time(self):
        start = timezone.now().replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
        self.weather.wind = lambda p, t: 40.0 if t >= start + timedelta(hours=10) else 5.0
        body = {"points": [[40.0, -89.0]], "start": start.isoformat(), "load_weight_lb": 10_000}
        point = self.post("/api/heatmap", body).json()["points"][0]
        self.assertEqual(point["level"][0], 0)
        self.assertEqual(point["level"][9], 0)
        self.assertEqual(point["level"][10], 2)
        self.assertEqual(point["level"][48], 2)
        self.assertLess(point["score"][0], point["score"][48])

    def test_heatmap_start_must_be_in_the_forecast_range(self):
        for start in ((timezone.now() - timedelta(days=30)).isoformat(), (timezone.now() + timedelta(days=40)).isoformat()):
            body = {"points": [[40.0, -89.0]], "start": start, "load_weight_lb": 1000}
            self.assertEqual(self.post("/api/heatmap", body).status_code, 400)

    def test_heatmap_validation(self):
        self.assertEqual(self.post("/api/heatmap", {"points": [], "start": depart_iso(), "load_weight_lb": 1}).status_code, 400)
        self.assertEqual(self.post("/api/heatmap", {"points": [[95, 0]], "start": depart_iso(), "load_weight_lb": 1}).status_code, 400)


class MiscEndpointTests(ApiTestCase):
    def test_health(self):
        self.assertEqual(self.client.get("/api/health").json(), {"status": "ok"})

    def test_geocode_suggestions(self):
        res = self.client.get("/api/geocode", {"q": "alpha"})
        self.assertEqual(res.json()["results"][0]["label"], "Alpha, US")


class ThrottleTests(ApiTestCase):
    def test_typeahead_and_planning_have_separate_limits(self):
        from rest_framework.throttling import ScopedRateThrottle

        with patch.dict(ScopedRateThrottle.THROTTLE_RATES, {"plan": "2/min", "geocode": "5/min"}):
            codes = [self.post("/api/analyze", self.payload()).status_code for _ in range(3)]
            self.assertEqual(codes, [200, 200, 429])
            # planning being throttled must not block typeahead
            self.assertEqual(self.client.get("/api/geocode", {"q": "alpha"}).status_code, 200)

    def test_health_is_never_throttled(self):
        from rest_framework.throttling import ScopedRateThrottle

        with patch.dict(ScopedRateThrottle.THROTTLE_RATES, {"plan": "1/min", "geocode": "1/min"}):
            self.assertTrue(all(self.client.get("/api/health").status_code == 200 for _ in range(5)))
