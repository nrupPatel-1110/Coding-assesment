from django.test import SimpleTestCase

from routing.services.risk import RAIN, SNOW, WIND, RiskLevel, assess, wind_level

L, M, H, S, N = RiskLevel.LOW, RiskLevel.MODERATE, RiskLevel.HIGH, RiskLevel.SEVERE, RiskLevel.NO_TRAVEL


class ThresholdTests(SimpleTestCase):
    def test_wind_bands(self):
        cases = [(0, L), (24.9, L), (25, M), (34, M), (34.9, M), (35, H), (44, H), (44.9, H), (45, S), (54, S), (54.9, S), (55, N), (80, N)]
        for value, expected in cases:
            with self.subTest(wind=value):
                self.assertEqual(WIND.level(value), expected)

    def test_rain_bands(self):
        cases = [(0, L), (0.09, L), (0.10, M), (0.24, M), (0.25, H), (0.49, H), (0.50, S), (1.00, S), (1.01, N)]
        for value, expected in cases:
            with self.subTest(rain=value):
                self.assertEqual(RAIN.level(value), expected)

    def test_snow_bands(self):
        cases = [(0, L), (0.4, L), (0.5, M), (0.99, M), (1.0, H), (1.99, H), (2.0, S), (3.0, S), (3.01, N)]
        for value, expected in cases:
            with self.subTest(snow=value):
                self.assertEqual(SNOW.level(value), expected)


class LoadRuleTests(SimpleTestCase):
    def test_55_mph_is_no_travel_for_any_load(self):
        for load in (0, 10_000, 80_000):
            self.assertEqual(wind_level(55, load), N)

    def test_45_to_54_mph_is_no_travel_over_30k(self):
        self.assertEqual(wind_level(45, 30_001), N)
        self.assertEqual(wind_level(54, 45_000), N)

    def test_45_to_54_mph_is_severe_at_or_under_30k(self):
        self.assertEqual(wind_level(50, 30_000), S)
        self.assertEqual(wind_level(50, 5_000), S)

    def test_35_to_44_mph_is_severe_over_40k(self):
        self.assertEqual(wind_level(35, 40_001), S)
        self.assertEqual(wind_level(44, 60_000), S)

    def test_35_to_44_mph_is_high_at_or_under_40k(self):
        self.assertEqual(wind_level(40, 40_000), H)
        self.assertEqual(wind_level(40, 10_000), H)

    def test_load_does_not_affect_light_wind(self):
        self.assertEqual(wind_level(30, 80_000), M)
        self.assertEqual(wind_level(10, 80_000), L)


class AssessmentTests(SimpleTestCase):
    def test_overall_is_worst_condition(self):
        a = assess(wind_mph=10, rain_in_hr=0.3, snow_in_hr=0.6, load_lb=20_000)
        self.assertEqual((a.wind, a.rain, a.snow), (L, H, M))
        self.assertEqual(a.level, H)
        self.assertEqual(a.driver, "rain")

    def test_load_rule_drives_overall(self):
        a = assess(wind_mph=40, rain_in_hr=0.0, snow_in_hr=0.0, load_lb=50_000)
        self.assertEqual(a.level, S)
        self.assertEqual(a.driver, "wind")

    def test_calm_dry_is_low_with_no_driver(self):
        a = assess(5, 0, 0, 30_000)
        self.assertEqual((a.level, a.driver), (L, "none"))

    def test_score_is_continuous_and_consistent_with_level(self):
        self.assertEqual(WIND.score(0), 0.0)
        self.assertAlmostEqual(WIND.score(25), 1.0)
        self.assertAlmostEqual(WIND.score(40), 2.5)
        self.assertEqual(WIND.score(70), 4.0)
        a = assess(40, 0, 0, 50_000)  # load rule lifts a 2.5 wind score to Severe (3.0)
        self.assertEqual(a.score, 3.0)
