from unittest.mock import patch

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from routing.services import geocoding
from routing.services.errors import GeocodingError
from routing.services.geocoding import Geocoder, Place


def photon(*features):
    return {"features": [{"geometry": {"coordinates": [lon, lat]}, "properties": props} for lat, lon, props in features]}


CHICAGO = (41.8755, -87.6244, {"name": "Chicago", "state": "Illinois", "country": "United States"})
CHICAGO_HEIGHTS = (41.5061, -87.6356, {"name": "Chicago Heights", "state": "Illinois", "country": "United States"})


class GeocoderTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def test_builds_readable_labels_without_repeats(self):
        data = photon((40.7, -74.0, {"name": "New York", "city": "New York", "state": "New York", "country": "United States"}))
        with patch.object(geocoding, "get_json", return_value=data):
            [place] = Geocoder().search("new york")
        self.assertEqual(place.label, "New York, United States")

    def test_removes_duplicate_results(self):
        data = photon(CHICAGO, CHICAGO)
        with patch.object(geocoding, "get_json", return_value=data):
            self.assertEqual(len(Geocoder().search("chicago")), 1)

    def test_results_are_cached(self):
        with patch.object(geocoding, "get_json", return_value=photon(CHICAGO)) as get:
            Geocoder().search("Chicago")
            Geocoder().search("chicago")
        self.assertEqual(get.call_count, 1)

    def test_typeahead_never_touches_nominatim(self):
        with override_settings(), patch.object(geocoding, "NOMINATIM_URL", "https://nominatim.example/search"):
            calls = []

            def fake_get(url, *args, **kwargs):
                calls.append(url)
                return photon()

            with patch.object(geocoding, "get_json", side_effect=fake_get):
                self.assertEqual(Geocoder().search("nowhere"), [])
        self.assertEqual(calls, [geocoding.PHOTON_URL])

    def test_photon_failure_returns_no_suggestions(self):
        import requests

        with patch.object(geocoding, "get_json", side_effect=requests.ConnectionError("down")):
            self.assertEqual(Geocoder().search("chicago"), [])

    def test_coordinates_skip_the_network(self):
        with patch.object(geocoding, "get_json") as get:
            [place] = Geocoder().search("41.88, -87.63")
        get.assert_not_called()
        self.assertEqual((place.lat, place.lon), (41.88, -87.63))


class ResolveTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def test_single_match_resolves(self):
        with patch.object(geocoding, "get_json", return_value=photon(CHICAGO)):
            self.assertEqual(Geocoder().resolve("Chicago").lat, 41.8755)

    def test_ambiguous_name_is_rejected(self):
        with patch.object(geocoding, "get_json", return_value=photon(CHICAGO, CHICAGO_HEIGHTS)):
            with self.assertRaisesRegex(GeocodingError, "multiple locations"):
                Geocoder().resolve("Chicago")

    def test_unknown_place_is_rejected(self):
        with patch.object(geocoding, "get_json", return_value=photon()):
            with self.assertRaisesRegex(GeocodingError, "Couldn't find"):
                Geocoder().resolve("zzzz")

    def test_configured_nominatim_is_used_on_submit_only(self):
        nominatim = [{"display_name": "Springfield, Illinois", "lat": "39.8", "lon": "-89.65"}]

        def fake_get(url, *args, **kwargs):
            return photon() if url == geocoding.PHOTON_URL else nominatim

        with patch.object(geocoding, "NOMINATIM_URL", "https://nominatim.example/search"), patch.object(geocoding, "get_json", side_effect=fake_get):
            place = Geocoder().resolve("Springfield IL")
        self.assertEqual(place, Place("Springfield, Illinois", 39.8, -89.65))
