"""Per-route weather analysis: checkpoints, ETAs, risk, mileage by level, summaries."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Protocol, Sequence

from .geometry import (
    LatLon,
    METERS_PER_MILE,
    point_at,
    sample_distances,
    simplify,
    slice_polyline,
)
from .osrm import RoutePath
from .risk import Assessment, RiskLevel, assess
from .weather import WeatherSeries


class WeatherProvider(Protocol):
    def fetch(self, points: list[LatLon], start: datetime, end: datetime) -> list[WeatherSeries]: ...


@dataclass
class Checkpoint:
    index: int
    mile: float
    lat: float
    lon: float
    eta: datetime
    wind_mph: float
    gust_mph: float
    rain_in_hr: float
    snow_in_hr: float
    assessment: Assessment
    covers_miles: float = 0.0  # stretch of road this checkpoint is taken to represent


@dataclass
class RouteAnalysis:
    route_id: str
    name: str
    route: RoutePath
    checkpoints: list[Checkpoint]
    miles_by_level: dict[RiskLevel, float]
    segments: list[tuple[RiskLevel, list[LatLon]]]
    depart: datetime
    eta: datetime
    avg_risk: float = 0.0
    # filled in by ranking
    rank: int = 0
    recommended: bool = False
    reason: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def distance_miles(self) -> float:
        return self.route.distance_m / METERS_PER_MILE

    @property
    def duration_s(self) -> float:
        return self.route.duration_s

    @property
    def no_travel_miles(self) -> float:
        return self.miles_by_level[RiskLevel.NO_TRAVEL]

    @property
    def severe_miles(self) -> float:
        return self.miles_by_level[RiskLevel.SEVERE]

    @property
    def high_miles(self) -> float:
        return self.miles_by_level[RiskLevel.HIGH]

    @property
    def max_level(self) -> RiskLevel:
        return max(c.assessment.level for c in self.checkpoints)

    @property
    def worst_checkpoint(self) -> Checkpoint:
        return max(self.checkpoints, key=lambda c: (c.assessment.level, c.assessment.score))


def checkpoint_coverage(distances_m: Sequence[float]) -> list[tuple[float, float]]:
    """Each checkpoint represents the road halfway to its neighbours (first starts at 0, last ends at total)."""
    n = len(distances_m)
    bounds = [distances_m[0]]
    bounds += [(distances_m[i] + distances_m[i + 1]) / 2 for i in range(n - 1)]
    bounds.append(distances_m[-1])
    return [(bounds[i], bounds[i + 1]) for i in range(n)]


@dataclass
class CheckpointPlan:
    """Where along a route we sample weather, and when the truck gets there."""

    distances: list[float]  # metres along the route
    points: list[LatLon]
    etas: list[datetime]


def plan_checkpoints(route: RoutePath, depart: datetime, interval_miles: float) -> CheckpointPlan:
    distances = sample_distances(route.length_m, interval_miles * METERS_PER_MILE)
    points = [point_at(route.coords, route.cum_m, d) for d in distances]
    etas = [depart + timedelta(seconds=route.seconds_at(d)) for d in distances]
    return CheckpointPlan(distances, points, etas)


def analyze_route(
    route_id: str,
    name: str,
    route: RoutePath,
    depart: datetime,
    load_lb: float,
    interval_miles: float,
    weather: WeatherProvider,
    plan: CheckpointPlan | None = None,
) -> RouteAnalysis:
    """Sample weather along `route` at the time the truck is expected to reach each checkpoint."""
    total_m = route.length_m
    plan = plan or plan_checkpoints(route, depart, interval_miles)
    distances, points, etas = plan.distances, plan.points, plan.etas

    series = weather.fetch(points, min(etas), max(etas))

    # We sample along the decoded polyline, but show OSRM's own distance, so rescale miles to match.
    scale = route.distance_m / total_m if total_m else 1.0

    checkpoints: list[Checkpoint] = []
    for i, (d, p, eta, s) in enumerate(zip(distances, points, etas, series)):
        sample = s.at(eta.timestamp())
        a = assess(sample.wind_mph, sample.rain_in_hr, sample.snow_in_hr, load_lb)
        checkpoints.append(
            Checkpoint(
                index=i,
                mile=d * scale / METERS_PER_MILE,
                lat=p[0],
                lon=p[1],
                eta=eta,
                wind_mph=sample.wind_mph,
                gust_mph=sample.gust_mph,
                rain_in_hr=sample.rain_in_hr,
                snow_in_hr=sample.snow_in_hr,
                assessment=a,
            )
        )

    miles_by_level = {lvl: 0.0 for lvl in RiskLevel}
    segments: list[tuple[RiskLevel, list[LatLon]]] = []
    weighted = 0.0
    for cp, (lo, hi) in zip(checkpoints, checkpoint_coverage(distances)):
        miles = (hi - lo) * scale / METERS_PER_MILE
        cp.covers_miles = miles
        miles_by_level[cp.assessment.level] += miles
        weighted += miles * int(cp.assessment.level)

        piece = slice_polyline(route.coords, route.cum_m, lo, hi)
        if segments and segments[-1][0] == cp.assessment.level:
            segments[-1][1].extend(piece[1:])  # merge neighbours with the same level
        else:
            segments.append((cp.assessment.level, piece))
    segments = [(lvl, simplify(path)) for lvl, path in segments]

    total_miles = sum(miles_by_level.values()) or 1.0
    return RouteAnalysis(
        route_id=route_id,
        name=name,
        route=route,
        checkpoints=checkpoints,
        miles_by_level=miles_by_level,
        segments=segments,
        depart=depart,
        eta=depart + timedelta(seconds=route.duration_s),
        avg_risk=weighted / total_miles,
    )


def utc(dt: datetime) -> datetime:
    return dt.astimezone(timezone.utc)
