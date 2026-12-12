"""Geocoding: Photon (typeahead friendly) with Nominatim as a fallback."""
from __future__ import annotations

import logging
import re
from hashlib import sha256
from dataclasses import asdict, dataclass

import requests
from django.conf import settings
from django.core.cache import cache

from .errors import GeocodingError
from .http import get_json

logger = logging.getLogger(__name__)

PHOTON_URL = "https://photon.komoot.io/api/"
NOMINATIM_URL = settings.NOMINATIM_URL
_LATLON_RE = re.compile(r"^\s*(-?\d{1,2}(?:\.\d+)?)\s*,\s*(-?\d{1,3}(?:\.\d+)?)\s*$")


@dataclass(frozen=True)
class Place:
    label: str
    lat: float
    lon: float

    def to_dict(self) -> dict:
        return asdict(self)


def parse_latlon(text: str) -> Place | None:
    """Accept raw 'lat,lon' input so drivers can paste coordinates."""
    m = _LATLON_RE.match(text)
    if not m:
        return None
    lat, lon = float(m.group(1)), float(m.group(2))
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return Place(label=f"{lat:.4f}, {lon:.4f}", lat=lat, lon=lon)


def _photon_label(props: dict) -> str:
    parts = [props.get("name"), props.get("street"), props.get("city") or props.get("county"), props.get("state"), props.get("country")]
    seen: list[str] = []
    for p in parts:
        if p and p not in seen:
            seen.append(p)
    return ", ".join(seen)


def _unique_places(places: list[Place]) -> list[Place]:
    unique: list[Place] = []
    seen: set[tuple[float, float, str]] = set()
    for place in places:
        key = (round(place.lat, 6), round(place.lon, 6), " ".join(place.label.casefold().split()))
        if key not in seen:
            seen.add(key)
            unique.append(place)
    return unique


def _search_photon(query: str, limit: int) -> list[Place]:
    data = get_json(PHOTON_URL, {"q": query, "limit": limit, "lang": "en"}, timeout=8, retries=1)
    places = []
    for feat in data.get("features", []):  # type: ignore[union-attr]
        lon, lat = feat["geometry"]["coordinates"]
        label = _photon_label(feat.get("properties", {}))
        if label:
            places.append(Place(label, float(lat), float(lon)))
    return _unique_places(places)


def _search_nominatim(query: str, limit: int) -> list[Place]:
    data = get_json(NOMINATIM_URL, {"q": query, "format": "jsonv2", "limit": limit}, timeout=10, retries=1)
    places = [Place(item["display_name"], float(item["lat"]), float(item["lon"])) for item in data]  # type: ignore[union-attr]
    return _unique_places(places)


class Geocoder:
    def search(self, query: str, limit: int = 5) -> list[Place]:
        query = query.strip()
        if len(query) < 2:
            return []
        direct = parse_latlon(query)
        if direct:
            return [direct]

        key = self._cache_key("photon", query, limit)
        cached = cache.get(key)
        if cached is not None:
            return cached

        places: list[Place] = []
        try:
            places = _search_photon(query, limit)
        except (requests.RequestException, ValueError, KeyError) as exc:
            logger.warning("_search_photon failed for %r: %s", query, exc)
        if places:
            cache.set(key, places, 24 * 3600)
        return places

    def resolve(self, query: str) -> Place:
        """Resolve a unique free-text location; ambiguous names need a picked suggestion."""
        direct = parse_latlon(query)
        if direct:
            return direct
        places = self.search(query, limit=5)
        if not places and NOMINATIM_URL:
            key = self._cache_key("nominatim", query, 5)
            places = cache.get(key)
            if places is None:
                try:
                    places = _search_nominatim(query, 5)
                except (requests.RequestException, ValueError, KeyError) as exc:
                    logger.warning("_search_nominatim failed for %r: %s", query, exc)
                    places = []
                if places:
                    cache.set(key, places, 24 * 3600)
        if not places:
            raise GeocodingError(f"Couldn't find a location matching '{query}'.")
        distinct = {(round(p.lat, 5), round(p.lon, 5)) for p in places}
        if len(distinct) > 1:
            raise GeocodingError(f"'{query}' matches multiple locations. Choose a specific suggestion or enter coordinates.")
        return places[0]

    @staticmethod
    def _cache_key(provider: str, query: str, limit: int) -> str:
        digest = sha256(query.casefold().encode("utf-8")).hexdigest()
        return f"geocode:{provider}:{limit}:{digest}"
