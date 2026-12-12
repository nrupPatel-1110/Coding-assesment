from django.test import SimpleTestCase

from routing.services.analysis import checkpoint_coverage
from routing.services.geometry import (
    METERS_PER_MILE,
    cumulative_distances,
    haversine_m,
    point_at,
    sample_distances,
    simplify,
    slice_polyline,
)


class GeometryTests(SimpleTestCase):
    def test_haversine_one_degree_latitude(self):
        self.assertAlmostEqual(haversine_m((0, 0), (1, 0)) / 1000, 111.19, delta=0.1)

    def test_point_at_interpolates_and_clamps(self):
        coords = [(0.0, 0.0), (0.0, 1.0), (0.0, 2.0)]
        cum = cumulative_distances(coords)
        mid = point_at(coords, cum, cum[-1] / 4)
        self.assertAlmostEqual(mid[1], 0.5, places=3)
        self.assertEqual(point_at(coords, cum, -5), coords[0])
        self.assertEqual(point_at(coords, cum, 1e12), coords[-1])

    def test_sample_distances_every_interval_and_includes_destination(self):
        total = 120 * METERS_PER_MILE
        got = [d / METERS_PER_MILE for d in sample_distances(total, 50 * METERS_PER_MILE)]
        self.assertEqual([round(g) for g in got], [0, 50, 100, 120])

    def test_sample_distances_drops_redundant_near_destination_point(self):
        total = 100.5 * METERS_PER_MILE
        got = [round(d / METERS_PER_MILE, 1) for d in sample_distances(total, 50 * METERS_PER_MILE)]
        self.assertEqual(got, [0.0, 50.0, 100.5])

    def test_sample_distances_short_route(self):
        self.assertEqual(len(sample_distances(3 * METERS_PER_MILE, 10 * METERS_PER_MILE)), 2)

    def test_coverage_partitions_the_route(self):
        distances = [0, 10, 25, 40]
        cover = checkpoint_coverage(distances)
        self.assertEqual(cover[0][0], 0)
        self.assertEqual(cover[-1][1], 40)
        self.assertAlmostEqual(sum(hi - lo for lo, hi in cover), 40)
        for (_, hi), (lo, _) in zip(cover, cover[1:]):
            self.assertEqual(hi, lo)

    def test_slice_polyline_endpoints(self):
        coords = [(0.0, 0.0), (0.0, 1.0), (0.0, 2.0)]
        cum = cumulative_distances(coords)
        piece = slice_polyline(coords, cum, cum[-1] * 0.25, cum[-1] * 0.75)
        self.assertAlmostEqual(piece[0][1], 0.5, places=3)
        self.assertAlmostEqual(piece[-1][1], 1.5, places=3)
        self.assertIn((0.0, 1.0), piece)

    def test_simplify_removes_collinear_points_but_keeps_corners(self):
        line = [(0.0, i * 0.001) for i in range(200)] + [(i * 0.001, 0.199) for i in range(1, 200)]
        out = simplify(line, tolerance_m=25)
        self.assertLess(len(out), 10)
        self.assertEqual(out[0], line[0])
        self.assertEqual(out[-1], line[-1])
        self.assertTrue(any(abs(p[1] - 0.199) < 0.002 and abs(p[0]) < 0.002 for p in out))  # corner kept
