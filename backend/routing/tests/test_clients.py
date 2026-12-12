"""Parsing / orchestration of the OSRM and Open-Meteo clients against canned upstream payloads."""
from datetime import datetime, timezone
from unittest.mock import patch

from django.core.cache import cache
from django.test import SimpleTestCase

from routing.services.geocoding import parse_latlon
from routing.services.heatmap import corridor_points
from routing.services.osrm import OsrmClient, summarize_roads
from routing.services.polyline import decode, encode
from routing.services.weather import OpenMeteoClient, WeatherSeries

from .fakes import straight_route


def osrm_route(coords_lonlat, distance, duration, steps=None):
    n = len(coords_lonlat) - 1
    latlon = [(lat, lon) for lon, lat in coords_lonlat]
    return {
        "geometry": encode(latlon, 6),
        "distance": distance,
        "duration": duration,
        "legs": [{"summary": "", "steps": steps or [], "annotation": {"duration": [duration / n] * n}}],
    }


class OsrmTests(SimpleTestCase):
    def test_parses_routes_applies_truck_factor_and_builds_profile(self):
        line = [[-90 + i * 0.5, 40.0] for i in range(9)]
        steps = [
            {"name": "Local Street", "distance": 2_000},
            {"name": "Veterans Parkway", "ref": "I 74", "distance": 150_000},
            {"name": "", "ref": "I 80;US 6", "distance": 180_000},
            {"name": "Elm Road", "distance": 8_000},
        ]
        payload = {"code": "Ok", "routes": [osrm_route(line, 340_000, 12_000, steps)]}
        with patch("routing.services.osrm.get_json", return_value=payload) as get:
            routes = OsrmClient("http://osrm.test", truck_factor=1.25).routes((40.0, -90.0), (40.0, -86.0))
        params = get.call_args_list[0].args[1]
        self.assertEqual(params["alternatives"], "3")
        self.assertEqual((params["steps"], params["geometries"]), ("true", "polyline6"))
        # only one OSRM route and top-up attempts hit the same canned payload -> duplicates rejected
        self.assertEqual(len(routes), 1)
        r = routes[0]
        self.assertAlmostEqual(r.duration_s, 15_000)
        self.assertEqual(r.via, "I 74, I 80, Elm Road")
        self.assertAlmostEqual(r.seconds_at(r.length_m), 15_000)
        self.assertAlmostEqual(r.seconds_at(r.length_m / 2), 7_500, delta=50)

    def test_uses_three_alternatives_when_osrm_returns_them(self):
        def line(lat):
            return [[-90 + i * 0.5, lat + (0.8 if 2 <= i <= 6 else 0) * (lat - 38)] for i in range(9)]

        payload = {"code": "Ok", "routes": [osrm_route(line(40), 340_000, 12_000), osrm_route(line(42), 360_000, 13_000), osrm_route(line(44), 380_000, 14_000)]}
        with patch("routing.services.osrm.get_json", return_value=payload):
            routes = OsrmClient("http://osrm.test", 1.0).routes((40.0, -90.0), (40.0, -86.0))
        self.assertEqual(len(routes), 3)
        self.assertEqual([round(r.duration_s) for r in routes], [12_000, 13_000, 14_000])


class WeatherClientTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    @staticmethod
    def payload_for(n, start_ts):
        times = [start_ts + 3600 * h for h in range(72)]
        item = {
            "hourly": {
                "time": times,
                "wind_speed_10m": [12.0] * 72,
                "wind_gusts_10m": [20.0] * 72,
                "rain": [0.05] * 72,
                "showers": [0.10] * 72,
                "snowfall": [0.0] * 72,
            }
        }
        return [item] * n if n > 1 else item

    def test_batches_caches_and_sums_rain_and_showers(self):
        now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
        start = now
        pts = [(40.0 + i, -90.0) for i in range(3)]
        calls = []

        def fake_get(url, params, **kw):
            calls.append(params)
            return self.payload_for(len(params["latitude"].split(",")), int(now.replace(hour=0).timestamp()))

        with patch("routing.services.weather.get_json", side_effect=fake_get):
            client = OpenMeteoClient()
            out = client.fetch(pts, start, start)
            self.assertEqual(len(out), 3)
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0]["wind_speed_unit"], "mph")
            self.assertEqual(calls[0]["precipitation_unit"], "inch")
            s = out[0].at(now.timestamp())
            self.assertAlmostEqual(s.rain_in_hr, 0.15)
            self.assertEqual(s.snow_in_hr, 0.0)
            client.fetch(pts, start, start)  # second call served from cache
            self.assertEqual(len(calls), 1)

    def test_same_grid_cell_requested_once(self):
        now = datetime.now(timezone.utc)
        pts = [(40.01, -90.01), (40.02, -90.02), (40.03, -89.98)]  # all round to (40.0, -90.0)
        calls = []

        def fake_get(url, params, **kw):
            calls.append(params)
            return self.payload_for(1, int(now.replace(hour=0, minute=0, second=0).timestamp()))

        with patch("routing.services.weather.get_json", side_effect=fake_get):
            OpenMeteoClient().fetch(pts, now, now)
        self.assertEqual(calls[0]["latitude"], "40.00")

    def test_rejects_dates_beyond_forecast_horizon(self):
        from datetime import timedelta

        from routing.services.errors import ForecastHorizonError

        far = datetime.now(timezone.utc) + timedelta(days=20)
        with self.assertRaises(ForecastHorizonError):
            OpenMeteoClient().fetch([(40.0, -90.0)], far, far)


class WeatherDataQualityTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def payload(self, **changes):
        base = int(datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
        hourly = {
            "time": [base + 3600 * h for h in range(72)],
            "wind_speed_10m": [10.0] * 72,
            "wind_gusts_10m": [15.0] * 72,
            "rain": [0.0] * 72,
            "showers": [0.0] * 72,
            "snowfall": [0.0] * 72,
        }
        hourly.update(changes)
        return {"hourly": hourly}

    def fetch(self, payload):
        now = datetime.now(timezone.utc)
        with patch("routing.services.weather.get_json", return_value=payload):
            return OpenMeteoClient().fetch([(40.0, -90.0)], now, now)

    def test_missing_gusts_do_not_fail_the_trip(self):
        gusts = [None] * 72
        [series] = self.fetch(self.payload(wind_gusts_10m=gusts))
        self.assertEqual(series.gust[5], series.wind[5])

    def test_missing_wind_or_snow_values_are_an_error_not_calm_weather(self):
        from routing.services.errors import WeatherError

        for field in ("wind_speed_10m", "snowfall", "rain"):
            bad = [1.0] * 72
            bad[10] = None
            with self.subTest(field=field), self.assertRaises(WeatherError):
                cache.clear()
                self.fetch(self.payload(**{field: bad}))

    def test_gaps_in_the_hourly_timeline_are_an_error(self):
        from routing.services.errors import WeatherError

        payload = self.payload()
        payload["hourly"]["time"][20] += 3600
        with self.assertRaises(WeatherError):
            self.fetch(payload)

    def test_short_windows_are_padded_so_trip_and_heatmap_share_cache_keys(self):
        from datetime import timedelta

        noon = datetime.now(timezone.utc).replace(hour=12, minute=0, second=0, microsecond=0)
        trip = OpenMeteoClient._date_window(noon, noon + timedelta(hours=6))
        heatmap = OpenMeteoClient._date_window(noon, noon + timedelta(hours=48))
        self.assertEqual(trip, heatmap)

    def test_padding_never_goes_past_the_forecast_horizon(self):
        from datetime import timedelta

        edge = datetime.now(timezone.utc) + timedelta(days=14, hours=-1)
        _, end = OpenMeteoClient._date_window(edge, edge + timedelta(hours=1))
        self.assertLessEqual(end, datetime.now(timezone.utc).date() + timedelta(days=15))


class WeatherSeriesTests(SimpleTestCase):
    def test_wind_uses_nearest_hour_precip_uses_hour_that_ends_after_eta(self):
        base = 1_800_000_000 - (1_800_000_000 % 3600)
        s = WeatherSeries(base, wind=[0, 10, 20, 30], gust=[0] * 4, rain=[0, 1, 2, 3], snow=[0] * 4)
        t = base + 3600 + 1200  # 20 minutes after hour 1
        sample = s.at(t)
        self.assertEqual(sample.wind_mph, 10)  # nearest hour = 1
        self.assertEqual(sample.rain_in_hr, 2)  # (hour1, hour2] interval -> reported at hour 2
        self.assertEqual(s.at(base - 99999).wind_mph, 0)  # clamped
        self.assertEqual(s.at(base + 99999).rain_in_hr, 3)


class MiscTests(SimpleTestCase):
    def test_parse_latlon(self):
        self.assertEqual(parse_latlon("41.88, -87.63").lat, 41.88)
        self.assertIsNone(parse_latlon("Chicago"))
        self.assertIsNone(parse_latlon("123, 10"))

    def test_corridor_points_are_bounded_and_deduped(self):
        a = straight_route((40.0, -100.0), (40.0, -80.0))
        b = straight_route((40.0, -100.0), (40.0, -80.0))  # identical -> shares sample points
        pts = corridor_points([a, b], max_points=60)
        self.assertLessEqual(len(pts), 60)
        self.assertEqual(len(pts), len(set(pts)))
        self.assertEqual(pts[0], (40.0, -100.0))


class PolylineTests(SimpleTestCase):
    def test_decodes_the_reference_example(self):
        # Example from Google's encoded polyline documentation (precision 5).
        got = decode("_p~iF~ps|U_ulLnnqC_mqNvxq`@", 5)
        self.assertEqual(got, [(38.5, -120.2), (40.7, -120.95), (43.252, -126.453)])

    def test_round_trip_at_osrm_precision(self):
        pts = [(41.878114, -87.629798), (41.9, -87.7), (-33.8688, 151.2093), (0.0, 0.0)]
        self.assertEqual(decode(encode(pts, 6), 6), pts)

    def test_truncated_input_raises(self):
        with self.assertRaises(ValueError):
            decode("_p~iF~ps|U_", 5)


class RouteSummaryTests(SimpleTestCase):
    def test_prefers_refs_and_keeps_driving_order(self):
        legs = [{"steps": [
            {"ref": "I 90", "name": "Skyway", "distance": 100},
            {"ref": "I 80", "name": "", "distance": 500},
            {"ref": "", "name": "Main St", "distance": 5},
            {"ref": "I 90", "name": "", "distance": 100},
        ]}]
        self.assertEqual(summarize_roads(legs), "I 90, I 80, Main St")

    def test_keeps_only_the_three_longest_roads(self):
        legs = [{"steps": [{"ref": r, "distance": d} for r, d in [("A", 1), ("B", 50), ("C", 40), ("D", 30)]]}]
        self.assertEqual(summarize_roads(legs), "B, C, D")

    def test_falls_back_when_steps_are_missing(self):
        self.assertEqual(summarize_roads([{"summary": "US 20"}]), "US 20")
        self.assertEqual(summarize_roads([{}]), "local roads")
