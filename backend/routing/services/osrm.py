"""Routing through OSRM.

We ask for up to three alternatives. On long trips OSRM often returns fewer, so the gap is filled
with routes forced through a point beside the main route. Those are dropped if they nearly repeat
a route we already have or are far longer than the main one.
"""
from __future__ import annotations

import logging
from bisect import bisect_right
from dataclasses import dataclass, field

import requests
from django.conf import settings

from .errors import RoutingError
from .geometry import (
    LatLon,
    METERS_PER_MILE,
    bearing_deg,
    cumulative_distances,
    offset_point,
    overlap_fraction,
    point_at,
    simplify,
)
from .http import get_json
from .polyline import decode

logger = logging.getLogger(__name__)

MAX_ROUTES = 3
DUPLICATE_OVERLAP = 0.90  # two routes sharing this much of their length count as the same route
MAX_DETOUR_RATIO = 1.6  # a forced detour may be at most 60% longer (or slower) than the main route
VIA_ROADS = 3  # how many road names go into a route's "via" label


@dataclass
class RoutePath:
    """A drivable route with a per-vertex time profile."""

    coords: list[LatLon]
    distance_m: float
    duration_s: float  # already scaled for trucks
    via: str
    requires_ferry: bool = False
    cum_m: list[float] = field(default_factory=list)  # haversine distance to each vertex
    cum_s: list[float] = field(default_factory=list)  # travel time to each vertex
    coarse: list[LatLon] = field(default_factory=list)  # ~150 m simplification, used to compare routes cheaply

    def __post_init__(self) -> None:
        if not self.cum_m:
            self.cum_m = cumulative_distances(self.coords)
        if not self.coarse:
            self.coarse = simplify(self.coords, 150.0)

    @property
    def length_m(self) -> float:
        return self.cum_m[-1]

    def seconds_at(self, dist_m: float) -> float:
        """Seconds since departure at `dist_m` metres along the route."""
        if dist_m <= 0:
            return 0.0
        if dist_m >= self.cum_m[-1]:
            return self.duration_s
        i = bisect_right(self.cum_m, dist_m)
        span = self.cum_m[i] - self.cum_m[i - 1]
        t = 0.0 if span == 0 else (dist_m - self.cum_m[i - 1]) / span
        return self.cum_s[i - 1] + (self.cum_s[i] - self.cum_s[i - 1]) * t


def _road_label(step: dict) -> str:
    ref = (step.get("ref") or "").split(";")[0].strip()
    return ref or (step.get("name") or "").strip()


def summarize_roads(legs: list[dict]) -> str:
    """Name the roads that carry most of the route, e.g. "I 80, I 76", in the order they are driven."""
    distance: dict[str, float] = {}
    for leg in legs:
        for step in leg.get("steps", []):
            label = _road_label(step)
            if label:
                distance[label] = distance.get(label, 0.0) + step.get("distance", 0.0)
    if not distance:
        fallback = [leg.get("summary", "") for leg in legs if leg.get("summary")]
        return ", ".join(fallback) or "local roads"
    biggest = sorted(distance, key=distance.get, reverse=True)[:VIA_ROADS]  # type: ignore[arg-type]
    return ", ".join(label for label in distance if label in biggest)


def _build_time_profile(coords: list[LatLon], cum_m: list[float], total_s: float, leg_durations: list[float] | None) -> list[float]:
    """Seconds since departure at each vertex.

    When OSRM's per-segment durations line up with the geometry we use them, which captures slow city
    stretches versus fast highway. If they don't, assume constant speed.
    """
    n = len(coords)
    if leg_durations is not None and len(leg_durations) == n - 1:
        cum_s = [0.0]
        for d in leg_durations:
            cum_s.append(cum_s[-1] + d)
        scale = total_s / cum_s[-1] if cum_s[-1] > 0 else 1.0
        return [s * scale for s in cum_s]
    total_m = cum_m[-1] or 1.0
    return [total_s * d / total_m for d in cum_m]


class OsrmClient:
    def __init__(self, base_url: str | None = None, truck_factor: float | None = None):
        self.base_url = (base_url or settings.OSRM_BASE_URL).rstrip("/")
        self.truck_factor = truck_factor if truck_factor is not None else settings.TRUCK_DURATION_FACTOR

    def _request(self, waypoints: list[LatLon], alternatives: int | None) -> list[RoutePath]:
        coord_str = ";".join(f"{lon:.6f},{lat:.6f}" for lat, lon in waypoints)
        # steps=true is the only way to get road names for the route summary.
        params = {"overview": "full", "geometries": "polyline6", "steps": "true", "annotations": "duration"}
        if alternatives:
            params["alternatives"] = str(alternatives)
        try:
            data = get_json(f"{self.base_url}/route/v1/driving/{coord_str}", params, timeout=45)
        except requests.HTTPError as exc:
            # OSRM replies 400 with a JSON body when there is no route or the input is bad.
            detail = ""
            try:
                detail = exc.response.json().get("message", "")  # type: ignore[union-attr]
            except Exception:  # noqa: BLE001
                pass
            raise RoutingError(f"Routing service rejected the request. {detail}".strip()) from exc
        except requests.RequestException as exc:
            raise RoutingError("The routing service is unavailable right now. Please try again shortly.") from exc

        if data.get("code") != "Ok" or not data.get("routes"):  # type: ignore[union-attr]
            raise RoutingError("No drivable route found between those locations.")
        return [self._parse_route(r) for r in data["routes"]]  # type: ignore[index]

    def _parse_route(self, raw: dict) -> RoutePath:
        coords = decode(raw["geometry"], 6)
        if len(coords) < 2:
            raise RoutingError("The routing service returned an empty route.")
        cum_m = cumulative_distances(coords)
        total_s = raw["duration"] * self.truck_factor

        leg_durations: list[float] | None = None
        legs = raw.get("legs", [])
        if legs and all("annotation" in leg for leg in legs):
            leg_durations = [d for leg in legs for d in leg["annotation"]["duration"]]
        cum_s = _build_time_profile(coords, cum_m, total_s, leg_durations)

        return RoutePath(
            coords=coords,
            distance_m=raw["distance"],
            duration_s=total_s,
            via=summarize_roads(legs),
            requires_ferry=any(
                step.get("mode") == "ferry"
                or "ferry" in (step.get("name") or "").lower()
                for leg in legs
                for step in leg.get("steps", [])
            ),
            cum_m=cum_m,
            cum_s=cum_s,
        )

    def routes(self, origin: LatLon, destination: LatLon) -> list[RoutePath]:
        """Return up to three distinct routes, fastest first."""
        found = [route for route in self._request([origin, destination], alternatives=MAX_ROUTES) if not route.requires_ferry]
        if not found:
            raise RoutingError("The available route crosses water and requires ferry travel, which this truck planner does not support.")
        found = self._dedupe(found)[:MAX_ROUTES]

        if len(found) < MAX_ROUTES:
            found = self._top_up(found, origin, destination)
        found.sort(key=lambda r: r.duration_s)
        return found

    @staticmethod
    def _dedupe(routes: list[RoutePath]) -> list[RoutePath]:
        unique: list[RoutePath] = []
        for r in routes:
            if all(overlap_fraction(r.coarse, u.coarse) < DUPLICATE_OVERLAP or overlap_fraction(u.coarse, r.coarse) < DUPLICATE_OVERLAP for u in unique):
                unique.append(r)
        return unique

    def _top_up(self, found: list[RoutePath], origin: LatLon, destination: LatLon) -> list[RoutePath]:
        primary = found[0]
        total = primary.length_m
        # Perpendicular detours of increasing size, alternating sides, at the midpoint then at 1/3 and 2/3.
        attempts = [(0.5, +90, 0.12), (0.5, -90, 0.12), (0.5, +90, 0.25), (0.5, -90, 0.25), (0.33, +90, 0.2), (0.67, -90, 0.2)]
        for frac, side, size in attempts:
            if len(found) >= MAX_ROUTES:
                break
            anchor = point_at(primary.coords, primary.cum_m, total * frac)
            ahead = point_at(primary.coords, primary.cum_m, min(total, total * frac + 2000))
            behind = point_at(primary.coords, primary.cum_m, max(0.0, total * frac - 2000))
            heading = bearing_deg(behind, ahead)
            offset_m = max(8 * METERS_PER_MILE, min(size * total, 75 * METERS_PER_MILE))
            via = offset_point(anchor, (heading + side) % 360, offset_m)
            try:
                candidates = self._request([origin, via, destination], alternatives=None)
            except RoutingError:
                continue
            cand = candidates[0]
            if cand.requires_ferry:
                continue
            if cand.distance_m > primary.distance_m * MAX_DETOUR_RATIO or cand.duration_s > primary.duration_s * MAX_DETOUR_RATIO:
                continue
            if any(overlap_fraction(cand.coarse, f.coarse) >= DUPLICATE_OVERLAP and overlap_fraction(f.coarse, cand.coarse) >= DUPLICATE_OVERLAP for f in found):
                continue
            found.append(cand)
        return found
