"""Pure geometry helpers: distances along a polyline, sampling, slicing and simplification."""
from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from typing import Sequence

LatLon = tuple[float, float]

EARTH_RADIUS_M = 6_371_008.8
METERS_PER_MILE = 1609.344


def haversine_m(a: LatLon, b: LatLon) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(min(1.0, math.sqrt(h)))


def cumulative_distances(coords: Sequence[LatLon]) -> list[float]:
    """Metres from the start to each vertex (same length as coords, first value 0)."""
    out = [0.0]
    for i in range(1, len(coords)):
        out.append(out[-1] + haversine_m(coords[i - 1], coords[i]))
    return out


def interpolate(a: LatLon, b: LatLon, t: float) -> LatLon:
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)


def point_at(coords: Sequence[LatLon], cum: Sequence[float], dist: float) -> LatLon:
    """Coordinate located `dist` metres along the polyline (clamped to its ends)."""
    if dist <= 0:
        return coords[0]
    if dist >= cum[-1]:
        return coords[-1]
    i = bisect_right(cum, dist)  # cum[i-1] <= dist < cum[i]
    span = cum[i] - cum[i - 1]
    t = 0.0 if span == 0 else (dist - cum[i - 1]) / span
    return interpolate(coords[i - 1], coords[i], t)


def slice_polyline(coords: Sequence[LatLon], cum: Sequence[float], start: float, end: float) -> list[LatLon]:
    """Sub-polyline between two distances along the line (endpoints interpolated)."""
    start = max(0.0, start)
    end = min(cum[-1], end)
    if end <= start:
        p = point_at(coords, cum, start)
        return [p, p]
    first = bisect_right(cum, start)
    last = bisect_left(cum, end)
    return [point_at(coords, cum, start), *coords[first:last], point_at(coords, cum, end)]


def sample_distances(total_m: float, interval_m: float) -> list[float]:
    """Checkpoint positions: origin, every `interval_m`, and always the destination."""
    if total_m <= 0:
        return [0.0]
    out = [0.0]
    d = interval_m
    while d < total_m - 1e-6:
        out.append(d)
        d += interval_m
    out.append(total_m)
    # A destination checkpoint a few metres after the previous one adds nothing.
    if len(out) > 2 and out[-1] - out[-2] < 0.05 * interval_m:
        out.pop(-2)
    return out


def _project(coords: Sequence[LatLon]) -> list[tuple[float, float]]:
    lat0 = math.radians(sum(c[0] for c in coords) / len(coords))
    kx = math.cos(lat0) * 111_320.0
    return [(c[1] * kx, c[0] * 110_540.0) for c in coords]


def simplify(coords: Sequence[LatLon], tolerance_m: float = 25.0) -> list[LatLon]:
    """Ramer-Douglas-Peucker (iterative) after a cheap radial-distance pre-filter.

    Keeps rendering and payload size manageable for 1000+ mile routes without visibly changing them.
    """
    if len(coords) <= 2:
        return list(coords)
    pts = _project(coords)

    # Radial pre-filter: drop vertices closer than a fraction of the tolerance to the last kept one.
    r2 = (tolerance_m * 0.4) ** 2
    keep_idx = [0]
    for i in range(1, len(pts) - 1):
        dx, dy = pts[i][0] - pts[keep_idx[-1]][0], pts[i][1] - pts[keep_idx[-1]][1]
        if dx * dx + dy * dy >= r2:
            keep_idx.append(i)
    keep_idx.append(len(pts) - 1)

    sub = [pts[i] for i in keep_idx]
    flags = [False] * len(sub)
    flags[0] = flags[-1] = True
    stack = [(0, len(sub) - 1)]
    tol2 = tolerance_m**2
    while stack:
        lo, hi = stack.pop()
        if hi <= lo + 1:
            continue
        (x1, y1), (x2, y2) = sub[lo], sub[hi]
        dx, dy = x2 - x1, y2 - y1
        seg2 = dx * dx + dy * dy
        worst, worst_i = -1.0, -1
        for i in range(lo + 1, hi):
            px, py = sub[i]
            if seg2 == 0:
                d2 = (px - x1) ** 2 + (py - y1) ** 2
            else:
                t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / seg2))
                d2 = (px - (x1 + t * dx)) ** 2 + (py - (y1 + t * dy)) ** 2
            if d2 > worst:
                worst, worst_i = d2, i
        if worst > tol2:
            flags[worst_i] = True
            stack.append((lo, worst_i))
            stack.append((worst_i, hi))
    return [coords[keep_idx[i]] for i, f in enumerate(flags) if f]


def min_distance_to_polyline_m(p: LatLon, line: Sequence[LatLon]) -> float:
    """Distance from a point to the nearest *segment* of a polyline (local flat-earth projection)."""
    kx = math.cos(math.radians(p[0])) * 111_320.0
    ky = 110_540.0
    best = float("inf")
    ax, ay = (line[0][1] - p[1]) * kx, (line[0][0] - p[0]) * ky
    for q in line[1:]:
        bx, by = (q[1] - p[1]) * kx, (q[0] - p[0]) * ky
        dx, dy = bx - ax, by - ay
        seg2 = dx * dx + dy * dy
        t = 0.0 if seg2 == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / seg2))
        d2 = (ax + t * dx) ** 2 + (ay + t * dy) ** 2
        if d2 < best:
            best = d2
        ax, ay = bx, by
    return math.sqrt(best)


def overlap_fraction(a: Sequence[LatLon], b: Sequence[LatLon], samples: int = 40, within_m: float = 1500.0) -> float:
    """Share of `a` (sampled) that lies within `within_m` of `b`. Used to reject duplicate routes.

    Both lines are simplified first (well under `within_m`) so the comparison stays cheap on long routes.
    """
    if len(a) < 2 or len(b) < 2:
        return 1.0
    a = simplify(a, 150.0)
    b = simplify(b, 150.0)
    cum = cumulative_distances(a)
    hits = 0
    for k in range(samples):
        p = point_at(a, cum, cum[-1] * k / (samples - 1))
        if min_distance_to_polyline_m(p, b) <= within_m:
            hits += 1
    return hits / samples


def offset_point(origin: LatLon, bearing_deg: float, distance_m: float) -> LatLon:
    """Destination point from `origin` travelling `distance_m` on `bearing_deg`."""
    br = math.radians(bearing_deg)
    lat1, lon1 = map(math.radians, origin)
    d = distance_m / EARTH_RADIUS_M
    lat2 = math.asin(math.sin(lat1) * math.cos(d) + math.cos(lat1) * math.sin(d) * math.cos(br))
    lon2 = lon1 + math.atan2(math.sin(br) * math.sin(d) * math.cos(lat1), math.cos(d) - math.sin(lat1) * math.sin(lat2))
    return (math.degrees(lat2), (math.degrees(lon2) + 540) % 360 - 180)


def bearing_deg(a: LatLon, b: LatLon) -> float:
    lat1, lat2 = math.radians(a[0]), math.radians(b[0])
    dlon = math.radians(b[1] - a[1])
    x = math.sin(dlon) * math.cos(lat2)
    y = math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(dlon)
    return (math.degrees(math.atan2(x, y)) + 360) % 360
