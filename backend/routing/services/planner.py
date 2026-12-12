"""Runs a trip analysis end to end: places, routes, weather and risk, ranking, response."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from .analysis import RouteAnalysis, analyze_route, plan_checkpoints
from .errors import BadRequestError
from .geocoding import Place
from .geometry import METERS_PER_MILE
from .heatmap import corridor_points
from .providers import Providers
from .recommendation import rank_routes
from .risk import RiskLevel

MIN_TRIP_MILES = 1.0


def _land_region(lat: float, lon: float) -> str:
    """Coarse connected-landmass check for obvious ocean-spanning truck trips.

    North and South America form one road-network region. Europe, Africa, and mainland
    Asia form another. Australia is separate. This is a guard for routes OSRM may join
    through an unmapped or unsupported water crossing; ferry legs are checked separately.
    """
    if lat < -10 and lon > 110:
        return "australia"
    if -30 <= lon <= 180:
        return "afro_eurasia"
    return "americas"


@dataclass(frozen=True)
class TripRequest:
    origin: Place | str
    destination: Place | str
    departure: datetime
    load_lb: float
    interval_miles: int


def _resolve(providers: Providers, loc: Place | str) -> Place:
    return loc if isinstance(loc, Place) else providers.geocoder.resolve(loc)


def plan_trip(req: TripRequest, providers: Providers) -> dict:
    origin = _resolve(providers, req.origin)
    destination = _resolve(providers, req.destination)

    if _land_region(origin.lat, origin.lon) != _land_region(destination.lat, destination.lon):
        raise BadRequestError("These locations are on separate landmasses. This planner supports road trips without sea crossings.")

    routes = providers.router.routes((origin.lat, origin.lon), (destination.lat, destination.lon))
    if routes[0].distance_m < MIN_TRIP_MILES * METERS_PER_MILE:
        raise BadRequestError("Origin and destination are too close together to plan a trip.")

    plans = [plan_checkpoints(r, req.departure, req.interval_miles) for r in routes]

    # Routes usually share a lot of road, so ask the weather API for every checkpoint in one go.
    # The per-route calls below are then served from the cache.
    all_points = [p for plan in plans for p in plan.points]
    all_etas = [t for plan in plans for t in plan.etas]
    providers.weather.fetch(all_points, min(all_etas), max(all_etas))

    analyses = [
        analyze_route(
            route_id=f"route-{i + 1}",
            name=f"Route {i + 1}",
            route=route,
            depart=req.departure,
            load_lb=req.load_lb,
            interval_miles=req.interval_miles,
            weather=providers.weather,
            plan=plan,
        )
        for i, (route, plan) in enumerate(zip(routes, plans))
    ]

    ranked = rank_routes(analyses)
    return serialize_plan(req, origin, destination, ranked, [a.route for a in analyses])


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _level_key(level: RiskLevel) -> str:
    return level.name.lower()


def _summary(a: RouteAnalysis) -> str:
    hours, minutes = divmod(round(a.duration_s / 60), 60)
    parts = [f"{a.distance_miles:.0f} mi, {hours}h {minutes:02d}m via {a.route.via}."]
    w = a.worst_checkpoint
    if a.max_level == RiskLevel.LOW:
        parts.append("Low risk along the whole route.")
    else:
        asm = w.assessment
        detail = {"wind": f"{w.wind_mph:.0f} mph wind", "rain": f"{w.rain_in_hr:.2f} in/hr rain", "snow": f"{w.snow_in_hr:.2f} in/hr snow"}[asm.driver]
        parts.append(f"Worst: {asm.level.label} ({detail}) near mile {w.mile:.0f}.")
        bad = a.severe_miles + a.no_travel_miles
        parts.append(f"{bad:.0f} mi Severe or worse, {a.high_miles:.0f} mi High." if (bad or a.high_miles) else "No High-or-worse stretches.")
    return " ".join(parts)


def serialize_route(a: RouteAnalysis) -> dict:
    return {
        "id": a.route_id,
        "name": a.name,
        "via": a.route.via,
        "rank": a.rank,
        "recommended": a.recommended,
        "reason": a.reason,
        "summary": _summary(a),
        "distance_miles": round(a.distance_miles, 1),
        "duration_minutes": round(a.duration_s / 60),
        "depart": _iso(a.depart),
        "eta": _iso(a.eta),
        "metrics": {
            "miles_by_level": {_level_key(lvl): round(m, 1) for lvl, m in a.miles_by_level.items()},
            "avg_risk": round(a.avg_risk, 2),
            "max_level": int(a.max_level),
            "max_level_label": a.max_level.label,
        },
        "segments": [
            {"level": int(lvl), "path": [[round(lat, 5), round(lon, 5)] for lat, lon in path]} for lvl, path in a.segments
        ],
        "checkpoints": [
            {
                "index": c.index,
                "mile": round(c.mile, 1),
                "lat": round(c.lat, 5),
                "lon": round(c.lon, 5),
                "eta": _iso(c.eta),
                "wind_mph": round(c.wind_mph, 1),
                "gust_mph": round(c.gust_mph, 1),
                "rain_in_hr": round(c.rain_in_hr, 2),
                "snow_in_hr": round(c.snow_in_hr, 2),
                "level": int(c.assessment.level),
                "level_label": c.assessment.level.label,
                "wind_level": int(c.assessment.wind),
                "rain_level": int(c.assessment.rain),
                "snow_level": int(c.assessment.snow),
                "driver": c.assessment.driver,
                "covers_miles": round(c.covers_miles, 1),
            }
            for c in a.checkpoints
        ],
    }


def serialize_plan(req: TripRequest, origin: Place, destination: Place, ranked: list[RouteAnalysis], paths: list) -> dict:
    return {
        "origin": origin.to_dict(),
        "destination": destination.to_dict(),
        "departure": _iso(req.departure),
        "load_weight_lb": req.load_lb,
        "sample_interval_miles": req.interval_miles,
        "recommended_route_id": ranked[0].route_id,
        "recommendation_reason": ranked[0].reason,
        "routes": [serialize_route(a) for a in ranked],
        "corridor_points": [[lat, lon] for lat, lon in corridor_points(paths)],
    }
