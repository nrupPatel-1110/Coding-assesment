"""Hourly weather from Open-Meteo, batched across locations and cached on a ~7 mile grid."""
from __future__ import annotations

import logging
import math
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

import requests
from django.conf import settings
from django.core.cache import cache

from .errors import ForecastHorizonError, WeatherError
from .geometry import LatLon
from .http import get_json

logger = logging.getLogger(__name__)

HOURLY_VARS = "wind_speed_10m,wind_gusts_10m,rain,showers,snowfall"
BATCH_SIZE = 40  # locations per request, keeps the URL short
GRID_DECIMALS = 1  # 0.1 degree is about 7 miles, finer than the forecast models themselves
MAX_FORECAST_DAYS = 16
MIN_WINDOW_DAYS = 3  # always fetch at least this many days so trip and heatmap requests share cache entries


@dataclass(frozen=True)
class WeatherSample:
    wind_mph: float
    gust_mph: float
    rain_in_hr: float
    snow_in_hr: float


@dataclass
class WeatherSeries:
    """Hourly values starting at `start_ts` (epoch seconds, UTC, on the hour)."""

    start_ts: int
    wind: list[float]
    gust: list[float]
    rain: list[float]
    snow: list[float]

    def _index(self, ts: float, *, ceil: bool) -> int:
        h = (ts - self.start_ts) / 3600.0
        i = math.ceil(h - 1e-9) if ceil else round(h)
        return max(0, min(len(self.wind) - 1, i))

    def at(self, ts: float) -> WeatherSample:
        """Conditions at an instant.

        Open-Meteo wind is an instantaneous value at the timestamp (nearest hour); precipitation
        fields are the *preceding* hour's total, so for a time inside (T-1h, T] we read hour T.
        """
        wi = self._index(ts, ceil=False)
        pi = self._index(ts, ceil=True)
        return WeatherSample(self.wind[wi], self.gust[wi], self.rain[pi], self.snow[pi])


def _num(v: object) -> float:
    if isinstance(v, (int, float)) and math.isfinite(float(v)):
        return float(v)
    raise WeatherError("Weather service returned incomplete hourly weather data.")


def _gusts(raw: list, wind: list[float]) -> list[float]:
    # Gusts are informational only (risk uses sustained wind), so a gap shouldn't fail the whole trip.
    return [float(g) if isinstance(g, (int, float)) and math.isfinite(float(g)) else w for g, w in zip(raw, wind)]


class OpenMeteoClient:
    def __init__(self) -> None:
        key = settings.OPEN_METEO_API_KEY
        host = "customer-api.open-meteo.com" if key else "api.open-meteo.com"
        self.url = f"https://{host}/v1/forecast"
        self.api_key = key
        self.ttl = settings.WEATHER_CACHE_SECONDS

    def fetch(self, points: list[LatLon], start: datetime, end: datetime) -> list[WeatherSeries]:
        """Hourly series covering [start, end] for each point, in the same order as `points`."""
        start_date, end_date = self._date_window(start, end)
        keys = [self._key(p, start_date, end_date) for p in points]
        unique: dict[tuple, LatLon] = {}
        for p, k in zip(points, keys):
            unique.setdefault(k, (k[0], k[1]))

        results: dict[tuple, WeatherSeries] = {}
        missing: list[tuple] = []
        for k in unique:
            hit = cache.get(self._cache_key(k))
            if hit is not None:
                results[k] = hit
            else:
                missing.append(k)

        if missing:
            batches = [missing[i : i + BATCH_SIZE] for i in range(0, len(missing), BATCH_SIZE)]
            with ThreadPoolExecutor(max_workers=min(4, len(batches))) as pool:
                for batch, series_list in zip(batches, pool.map(lambda b: self._request(b, start_date, end_date), batches)):
                    for k, series in zip(batch, series_list):
                        results[k] = series
                        cache.set(self._cache_key(k), series, self.ttl)
        ordered = [results[k] for k in keys]
        start_ts, end_ts = start.timestamp(), end.timestamp()
        if any(
            not series.wind
            or series.start_ts > start_ts
            or series.start_ts + (len(series.wind) - 1) * 3600 < end_ts
            for series in ordered
        ):
            raise WeatherError("Weather service returned an incomplete hourly forecast for part of the route.")
        return ordered

    @staticmethod
    def _date_window(start: datetime, end: datetime) -> tuple[date, date]:
        start_date = (start - timedelta(hours=1)).astimezone(timezone.utc).date()
        end_date = (end + timedelta(hours=1)).astimezone(timezone.utc).date()
        last_day = datetime.now(timezone.utc).date() + timedelta(days=MAX_FORECAST_DAYS - 1)
        if end_date > last_day:
            raise ForecastHorizonError(
                f"The requested trip or forecast extends beyond the available {MAX_FORECAST_DAYS}-day weather forecast. "
                "Choose an earlier departure or a shorter trip."
            )
        # Pad short windows so a trip and the 48h heatmap for the same departure hit the same cache keys.
        padded = min(start_date + timedelta(days=MIN_WINDOW_DAYS - 1), last_day)
        return start_date, max(end_date, padded)

    @staticmethod
    def _key(p: LatLon, start_date: date, end_date: date) -> tuple:
        return (round(p[0], GRID_DECIMALS), round(p[1], GRID_DECIMALS), start_date.isoformat(), end_date.isoformat())

    @staticmethod
    def _cache_key(k: tuple) -> str:
        return "wx:%s:%s:%s:%s" % k

    def _request(self, batch: list[tuple], start_date: date, end_date: date) -> list[WeatherSeries]:
        params = {
            "latitude": ",".join(f"{k[0]:.2f}" for k in batch),
            "longitude": ",".join(f"{k[1]:.2f}" for k in batch),
            "hourly": HOURLY_VARS,
            "wind_speed_unit": "mph",
            "precipitation_unit": "inch",
            "timeformat": "unixtime",
            "timezone": "GMT",
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
        }
        if self.api_key:
            params["apikey"] = self.api_key
        try:
            data = get_json(self.url, params, timeout=30)
        except requests.RequestException as exc:
            logger.warning("Open-Meteo request failed: %s", exc)
            response = getattr(exc, "response", None)
            if response is not None and response.status_code == 429:
                raise WeatherError("The weather service is rate-limited right now. Wait a little and try again.") from exc
            raise WeatherError("The weather service is unavailable right now. Please try again shortly.") from exc
        return self._parse(data, len(batch))

    @staticmethod
    def _parse(data: object, expected: int) -> list[WeatherSeries]:
        items = data if isinstance(data, list) else [data]  # single location => bare object
        if len(items) != expected:
            raise WeatherError("Weather service returned an unexpected response.")
        out: list[WeatherSeries] = []
        for item in items:
            h = item.get("hourly") if isinstance(item, dict) else None
            if not isinstance(h, dict) or not isinstance(h.get("time"), list) or not h["time"]:
                raise WeatherError("Weather service returned no hourly data for part of the route.")
            times = h["time"]
            if any(not isinstance(t, (int, float)) or not math.isfinite(float(t)) for t in times):
                raise WeatherError("Weather service returned incomplete hourly weather data.")
            if any(times[i] - times[i - 1] != 3600 for i in range(1, len(times))):
                raise WeatherError("Weather service returned an incomplete hourly forecast.")
            fields = ("wind_speed_10m", "wind_gusts_10m", "rain", "showers", "snowfall")
            if any(not isinstance(h.get(field), list) or len(h[field]) != len(times) for field in fields):
                raise WeatherError("Weather service returned incomplete hourly weather data.")
            wind = [_num(v) for v in h["wind_speed_10m"]]
            rain = [_num(a) + _num(b) for a, b in zip(h["rain"], h["showers"])]  # rain + showers
            out.append(
                WeatherSeries(
                    start_ts=int(h["time"][0]),
                    wind=wind,
                    gust=_gusts(h["wind_gusts_10m"], wind),
                    rain=rain,
                    snow=[_num(v) for v in h["snowfall"]],
                )
            )
        return out
