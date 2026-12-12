"""Google encoded-polyline helpers. OSRM can return geometry this way, which is far smaller than GeoJSON."""
from __future__ import annotations

from typing import Iterable, Sequence

LatLon = tuple[float, float]


def decode(encoded: str, precision: int = 6) -> list[LatLon]:
    factor = 10**precision
    coords: list[LatLon] = []
    index = lat = lon = 0
    length = len(encoded)

    def next_value() -> int:
        nonlocal index
        result = shift = 0
        while True:
            if index >= length:
                raise ValueError("Truncated polyline")
            byte = ord(encoded[index]) - 63
            index += 1
            result |= (byte & 0x1F) << shift
            shift += 5
            if byte < 0x20:
                break
        return ~(result >> 1) if result & 1 else result >> 1

    while index < length:
        lat += next_value()
        lon += next_value()
        coords.append((lat / factor, lon / factor))
    return coords


def encode(coords: Iterable[Sequence[float]], precision: int = 6) -> str:
    factor = 10**precision
    out: list[str] = []
    prev_lat = prev_lon = 0

    def write(value: int) -> None:
        value = ~(value << 1) if value < 0 else value << 1
        while value >= 0x20:
            out.append(chr((0x20 | (value & 0x1F)) + 63))
            value >>= 5
        out.append(chr(value + 63))

    for lat, lon in coords:
        ilat, ilon = round(lat * factor), round(lon * factor)
        write(ilat - prev_lat)
        write(ilon - prev_lon)
        prev_lat, prev_lon = ilat, ilon
    return "".join(out)
