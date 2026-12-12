"""Weather risk classification.

Threshold semantics (the brief's table leaves small gaps/overlaps between bands, e.g. wind
"25-34" then "35-44", rain "0.10-0.25" then "0.25-0.50"). We treat each band's *lower bound as
inclusive*, so a value on a shared boundary lands in the more severe band, and continuous values
such as 34.6 mph fall in the band below the next lower bound:

    Wind  mph    : <25 Low | [25,35) Moderate | [35,45) High | [45,55) Severe | >=55 No Travel
    Rain  in/hr  : <0.10 Low | [0.10,0.25) Mod | [0.25,0.50) High | [0.50,1.00] Severe | >1.00 No Travel
    Snow  in/hr  : <0.5 Low  | [0.5,1.0) Mod    | [1.0,2.0) High   | [2.0,3.0] Severe   | >3.0 No Travel

Wind's top band is inclusive (">=55 mph") while rain/snow's are exclusive (">1.00", ">3.0"),
exactly as written in the brief.

Load rules (wind only, applied on top of the table):
    >=55 mph                 -> No Travel for any load
    45-54 mph and > 30,000 lb -> No Travel
    35-44 mph and > 40,000 lb -> at least Severe
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum


class RiskLevel(IntEnum):
    LOW = 0
    MODERATE = 1
    HIGH = 2
    SEVERE = 3
    NO_TRAVEL = 4

    @property
    def label(self) -> str:
        return {
            RiskLevel.LOW: "Low",
            RiskLevel.MODERATE: "Moderate",
            RiskLevel.HIGH: "High",
            RiskLevel.SEVERE: "Severe",
            RiskLevel.NO_TRAVEL: "No Travel",
        }[self]


@dataclass(frozen=True)
class Thresholds:
    moderate: float
    high: float
    severe: float
    no_travel: float
    no_travel_inclusive: bool = False

    def level(self, value: float) -> RiskLevel:
        beyond = value >= self.no_travel if self.no_travel_inclusive else value > self.no_travel
        if beyond:
            return RiskLevel.NO_TRAVEL
        if value >= self.severe:
            return RiskLevel.SEVERE
        if value >= self.high:
            return RiskLevel.HIGH
        if value >= self.moderate:
            return RiskLevel.MODERATE
        return RiskLevel.LOW

    def score(self, value: float) -> float:
        """Continuous 0-4 score (piecewise linear between band edges) used by the heatmap."""
        anchors = (0.0, self.moderate, self.high, self.severe, self.no_travel)
        if value <= 0:
            return 0.0
        if value >= anchors[-1]:
            return 4.0
        for i in range(len(anchors) - 1):
            lo, hi = anchors[i], anchors[i + 1]
            if value < hi:
                return i + (value - lo) / (hi - lo)
        return 4.0


WIND = Thresholds(moderate=25, high=35, severe=45, no_travel=55, no_travel_inclusive=True)
RAIN = Thresholds(moderate=0.10, high=0.25, severe=0.50, no_travel=1.00)
SNOW = Thresholds(moderate=0.5, high=1.0, severe=2.0, no_travel=3.0)

# Load rule constants
NO_TRAVEL_WIND_MPH = 55
HEAVY_LOAD_NO_TRAVEL_WIND_MPH = 45
HEAVY_LOAD_NO_TRAVEL_LB = 30_000
SEVERE_WIND_MPH = 35
SEVERE_LOAD_LB = 40_000


def wind_level(wind_mph: float, load_lb: float) -> RiskLevel:
    """Wind classification including the load-based escalations."""
    level = WIND.level(wind_mph)
    if wind_mph >= NO_TRAVEL_WIND_MPH:
        return RiskLevel.NO_TRAVEL
    if wind_mph >= HEAVY_LOAD_NO_TRAVEL_WIND_MPH and load_lb > HEAVY_LOAD_NO_TRAVEL_LB:
        return RiskLevel.NO_TRAVEL
    if SEVERE_WIND_MPH <= wind_mph < HEAVY_LOAD_NO_TRAVEL_WIND_MPH and load_lb > SEVERE_LOAD_LB:
        return max(level, RiskLevel.SEVERE)
    return level


@dataclass(frozen=True)
class Assessment:
    level: RiskLevel
    wind: RiskLevel
    rain: RiskLevel
    snow: RiskLevel
    driver: str  # which condition produced the overall level ("wind" | "rain" | "snow" | "none")
    score: float  # continuous 0-4 value for heatmaps


def assess(wind_mph: float, rain_in_hr: float, snow_in_hr: float, load_lb: float) -> Assessment:
    """Overall risk at a point = the worst of the three conditions."""
    wind = wind_level(wind_mph, load_lb)
    rain = RAIN.level(rain_in_hr)
    snow = SNOW.level(snow_in_hr)
    overall = max(wind, rain, snow)

    driver = "none"
    if overall > RiskLevel.LOW:
        # Ties resolve wind > snow > rain (wind first: it's the only load-sensitive factor).
        for name, lvl in (("wind", wind), ("snow", snow), ("rain", rain)):
            if lvl == overall:
                driver = name
                break

    score = max(
        WIND.score(wind_mph),
        RAIN.score(rain_in_hr),
        SNOW.score(snow_in_hr),
        float(overall),  # makes load escalations visible on the heatmap too
    )
    return Assessment(overall, wind, rain, snow, driver, min(score, 4.0))
