"""Deterministic stand-ins for routing / weather so logic can be tested without the network."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Callable

from routing.services.geometry import LatLon, cumulative_distances
from routing.services.osrm import RoutePath
from routing.services.weather import WeatherSeries


def straight_route(start: LatLon = (40.0, -90.0), end: LatLon = (40.0, -86.0), *, n: int = 200, hours: float = 4.0, via: str = "I-70") -> RoutePath:
    """Straight west->east line, constant speed."""
    coords = [(start[0] + (end[0] - start[0]) * i / n, start[1] + (end[1] - start[1]) * i / n) for i in range(n + 1)]
    cum = cumulative_distances(coords)
    total_s = hours * 3600
    return RoutePath(
        coords=coords,
        distance_m=cum[-1],
        duration_s=total_s,
        via=via,
        cum_m=cum,
        cum_s=[total_s * d / cum[-1] for d in cum],
    )


Field = Callable[[LatLon, datetime], float]


class FakeWeather:
    """Weather defined by functions of (point, time). Defaults to calm and dry."""

    def __init__(self, wind: Field | None = None, rain: Field | None = None, snow: Field | None = None):
        self.wind = wind or (lambda p, t: 5.0)
        self.rain = rain or (lambda p, t: 0.0)
        self.snow = snow or (lambda p, t: 0.0)
        self.calls: list[tuple[list[LatLon], datetime, datetime]] = []

    def fetch(self, points: list[LatLon], start: datetime, end: datetime) -> list[WeatherSeries]:
        self.calls.append((list(points), start, end))
        first = (start - timedelta(hours=2)).replace(minute=0, second=0, microsecond=0)
        hours = int((end - first).total_seconds() // 3600) + 4
        out = []
        for p in points:
            times = [first + timedelta(hours=h) for h in range(hours)]
            out.append(
                WeatherSeries(
                    start_ts=int(first.timestamp()),
                    wind=[self.wind(p, t) for t in times],
                    gust=[self.wind(p, t) * 1.3 for t in times],
                    rain=[self.rain(p, t) for t in times],
                    snow=[self.snow(p, t) for t in times],
                )
            )
        return out
