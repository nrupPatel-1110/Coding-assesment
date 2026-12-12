"""Composition root for external services. Views call get_providers(); tests patch it."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

from .geocoding import Geocoder
from .osrm import OsrmClient
from .weather import OpenMeteoClient


@dataclass(frozen=True)
class Providers:
    geocoder: Geocoder
    router: OsrmClient
    weather: OpenMeteoClient


@lru_cache(maxsize=1)
def get_providers() -> Providers:
    return Providers(geocoder=Geocoder(), router=OsrmClient(), weather=OpenMeteoClient())
