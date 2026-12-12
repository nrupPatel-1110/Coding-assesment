from datetime import datetime, timedelta, timezone

from django.test import SimpleTestCase

from routing.services.geocoding import Place
from routing.services.planner import TripRequest, plan_trip
from routing.services.providers import Providers

from .fakes import FakeWeather, straight_route
from .test_api import FakeGeocoder, FakeRouter


class PlannerTests(SimpleTestCase):
    def request(self):
        depart = datetime.now(timezone.utc) + timedelta(hours=2)
        return TripRequest(Place("A", 40.0, -90.0), Place("B", 40.0, -86.0), depart, 42_000, 25)

    def test_weather_is_requested_once_for_all_routes(self):
        weather = FakeWeather()
        # Three routes, but the weather client is asked for the combined checkpoints first,
        # then once per route (cache hits in production).
        plan_trip(self.request(), Providers(FakeGeocoder(), FakeRouter(), weather))
        first_points, *_ = weather.calls[0]
        per_route = [len(points) for points, *_ in weather.calls[1:]]
        self.assertEqual(len(weather.calls), 4)
        self.assertEqual(len(first_points), sum(per_route))

    def test_too_short_trip_is_rejected(self):
        from routing.services.errors import BadRequestError

        tiny = straight_route((40.0, -90.0), (40.0, -89.99), n=10, hours=0.01)
        with self.assertRaises(BadRequestError):
            plan_trip(self.request(), Providers(FakeGeocoder(), FakeRouter([tiny]), FakeWeather()))

    def test_response_is_sorted_best_first_and_marks_one_recommendation(self):
        weather = FakeWeather(wind=lambda p, t: 46.0 if p[0] > 40.2 else 5.0)  # 46 mph + 42,000 lb load = No Travel
        plan = plan_trip(self.request(), Providers(FakeGeocoder(), FakeRouter(), weather))
        flags = [r["recommended"] for r in plan["routes"]]
        self.assertEqual(flags, [True, False, False])
        self.assertEqual(plan["recommended_route_id"], plan["routes"][0]["id"])
        northern = next(r for r in plan["routes"] if r["via"] == "US-136")
        self.assertGreater(northern["metrics"]["miles_by_level"]["no_travel"], 0)
        self.assertGreater(northern["rank"], 1)
