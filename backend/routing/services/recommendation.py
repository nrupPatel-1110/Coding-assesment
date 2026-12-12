"""Ranking of analysed routes.

Lexicographic preference, as specified by the brief, with one safety addition up front:

    0. Fewest No-Travel miles   (a route through No-Travel conditions is never preferred over one without)
    1. Fewest Severe miles
    2. Fewest High miles
    3. Lowest average risk      (mileage-weighted mean of the 0-4 risk level)
    4. Shortest travel time

Miles are compared at 0.1 mi and average risk at 0.01 so float noise can't decide a ranking.
"""
from __future__ import annotations

from .analysis import RouteAnalysis

CRITERIA = (
    ("No-Travel miles", lambda r: round(r.no_travel_miles, 1), "mi"),
    ("Severe miles", lambda r: round(r.severe_miles, 1), "mi"),
    ("High miles", lambda r: round(r.high_miles, 1), "mi"),
    ("average risk", lambda r: round(r.avg_risk, 2), ""),
    ("travel time", lambda r: round(r.duration_s / 60), "min"),
)


def sort_key(route: RouteAnalysis) -> tuple:
    return tuple(fn(route) for _, fn, _ in CRITERIA)


def rank_routes(routes: list[RouteAnalysis]) -> list[RouteAnalysis]:
    """Order routes best-first and annotate rank / recommended / reason on each."""
    ordered = sorted(routes, key=sort_key)
    for i, r in enumerate(ordered):
        r.rank = i + 1
        r.recommended = i == 0
    best = ordered[0]
    best.reason = _explain(best, ordered[1:])
    for r in ordered[1:]:
        r.reason = _compare_to_best(r, best)
    return ordered


def _fmt(value: float, unit: str) -> str:
    if unit == "mi":
        return f"{value:.1f} mi"
    if unit == "min":
        return f"{int(value)} min"
    return f"{value:.2f}"


def _first_difference(a: RouteAnalysis, b: RouteAnalysis) -> tuple[str, float, float, str] | None:
    for name, fn, unit in CRITERIA:
        va, vb = fn(a), fn(b)
        if va != vb:
            return name, va, vb, unit
    return None


def _explain(best: RouteAnalysis, others: list[RouteAnalysis]) -> str:
    if not others:
        return "Only one route was available."
    runner_up = others[0]
    diff = _first_difference(best, runner_up)
    fastest = min([best, *others], key=lambda r: r.duration_s)
    if diff is None:
        text = "Tied with the next route on every weather measure; chosen as the shortest."
    else:
        name, va, vb, unit = diff
        if name == "travel time":
            weather_tied_across_routes = all(
                all(fn(best) == fn(route) for _, fn, _ in CRITERIA[:-1]) for route in others
            )
            if weather_tied_across_routes:
                text = f"Weather risk is equivalent across routes, so the quickest ({_fmt(va, unit)}) is recommended."
            else:
                text = f"Weather risk ties with the next-best route, so the quicker ({_fmt(va, unit)}) is recommended."
        else:
            text = f"Lowest {name}: {_fmt(va, unit)} vs {_fmt(vb, unit)} on the next best route."
    if fastest is not best:
        extra_min = round((best.duration_s - fastest.duration_s) / 60)
        text += f" Takes {extra_min} min longer than the fastest route ({fastest.name})."
    if best.no_travel_miles > 0:
        text += " Warning: every route includes No-Travel conditions; consider delaying departure."
    return text


def _compare_to_best(route: RouteAnalysis, best: RouteAnalysis) -> str:
    diff = _first_difference(best, route)
    if diff is None:
        return "Equivalent to the recommended route."
    name, vb, vr, unit = diff
    if name == "travel time":
        return f"Same weather risk as the recommended route but {_fmt(vr - vb, unit)} slower."
    return f"More {name} than the recommended route ({_fmt(vr, unit)} vs {_fmt(vb, unit)})."
