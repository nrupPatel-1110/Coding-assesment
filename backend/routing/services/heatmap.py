"""Corridor sampling and the 0-48 hour forecast grid behind the weather heatmap."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Sequence

from .analysis import WeatherProvider
from .geometry import LatLon, METERS_PER_MILE, point_at
from .osrm import RoutePath
from .risk import assess

FORECAST_HOURS = 48
MAX_CORRIDOR_POINTS = 140
MIN_SPACING_MILES = 15.0
DEDUPE_DEGREES = 0.12  # ~8 mi: nearby routes share sample points instead of doubling API cost


def corridor_points(routes: Sequence[RoutePath], max_points: int = MAX_CORRIDOR_POINTS) -> list[LatLon]:
    """Evenly spaced sample points along every route, de-duplicated where routes overlap."""
    if not routes:
        return []
    total_miles = sum(r.length_m for r in routes) / METERS_PER_MILE
    spacing = max(MIN_SPACING_MILES, total_miles / max_points) * 1.1

    seen: set[tuple[int, int]] = set()
    points: list[LatLon] = []
    for r in routes:
        n = max(1, round(r.length_m / (spacing * METERS_PER_MILE)))
        for k in range(n + 1):
            p = point_at(r.coords, r.cum_m, r.length_m * k / n)
            cell = (round(p[0] / DEDUPE_DEGREES), round(p[1] / DEDUPE_DEGREES))
            if cell not in seen:
                seen.add(cell)
                points.append((round(p[0], 4), round(p[1], 4)))
    return points[:max_points]


def build_heatmap(points: Sequence[LatLon], start: datetime, load_lb: float, weather: WeatherProvider, hours: int = FORECAST_HOURS) -> dict:
    """Risk for each point for each hour from `start` (floored to the hour) to start + `hours`.

    Arrays are column-oriented per point so the client can scrub the slider with no further requests.
    """
    start_hour = start.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)
    end_hour = start_hour + timedelta(hours=hours)
    series_list = weather.fetch(list(points), start_hour, end_hour)

    out_points = []
    for (lat, lon), series in zip(points, series_list):
        score, level, wind, rain, snow = [], [], [], [], []
        for h in range(hours + 1):
            ts = (start_hour + timedelta(hours=h)).timestamp()
            s = series.at(ts)
            a = assess(s.wind_mph, s.rain_in_hr, s.snow_in_hr, load_lb)
            score.append(round(a.score, 2))
            level.append(int(a.level))
            wind.append(round(s.wind_mph))
            rain.append(round(s.rain_in_hr, 2))
            snow.append(round(s.snow_in_hr, 2))
        out_points.append({"lat": lat, "lon": lon, "score": score, "level": level, "wind": wind, "rain": rain, "snow": snow})

    return {"start": start_hour.isoformat().replace("+00:00", "Z"), "hours": hours, "points": out_points}
