from bisect import bisect_right
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from enum import IntEnum
from itertools import pairwise
from math import fsum, isfinite


class RiskLevel(IntEnum):
    LOW = 0
    MODERATE = 1
    HIGH = 2
    SEVERE = 3
    NO_TRAVEL = 4


@dataclass(frozen=True)
class WeatherCheckpoint:
    mile: float
    wind_mph: float
    rain_in_per_hour: float
    snow_in_per_hour: float


@dataclass(frozen=True)
class ScoredCheckpoint:
    mile: float
    risk: RiskLevel


@dataclass(frozen=True)
class RouteAssessment:
    route_id: str
    checkpoints: tuple[ScoredCheckpoint, ...]
    miles_by_risk: dict[RiskLevel, float]
    average_risk: float
    duration_minutes: float

    @property
    def is_eligible(self) -> bool:
        return self.miles_by_risk[RiskLevel.NO_TRAVEL] == 0


def _require_nonnegative(value: float, name: str) -> None:
    if not isfinite(value) or value < 0:
        raise ValueError(f"{name} must be finite and nonnegative")


def _precipitation_risk(
    rate: float, lower_bounds: tuple[float, float, float], no_travel_above: float
) -> RiskLevel:
    if rate > no_travel_above:
        return RiskLevel.NO_TRAVEL

    # Overlapping bands use the higher risk at their shared boundary.
    return RiskLevel(bisect_right(lower_bounds, rate))


def classify_weather(
    wind_mph: float, rain_in_per_hour: float, snow_in_per_hour: float, *, load_lb: float
) -> RiskLevel:
    _require_nonnegative(load_lb, "load_lb")
    _require_nonnegative(wind_mph, "wind_mph")
    _require_nonnegative(rain_in_per_hour, "rain_in_per_hour")
    _require_nonnegative(snow_in_per_hour, "snow_in_per_hour")

    wind_risk = RiskLevel(bisect_right((25, 35, 45, 55), wind_mph))
    if wind_risk == RiskLevel.SEVERE and load_lb > 30_000:
        wind_risk = RiskLevel.NO_TRAVEL
    elif wind_risk == RiskLevel.HIGH and load_lb > 40_000:
        wind_risk = RiskLevel.SEVERE

    rain_risk = _precipitation_risk(rain_in_per_hour, (0.10, 0.25, 0.50), 1.00)
    snow_risk = _precipitation_risk(snow_in_per_hour, (0.5, 1.0, 2.0), 3.0)
    return max(wind_risk, rain_risk, snow_risk)


def classify_checkpoint(checkpoint: WeatherCheckpoint, *, load_lb: float) -> RiskLevel:
    return classify_weather(
        checkpoint.wind_mph, checkpoint.rain_in_per_hour, checkpoint.snow_in_per_hour,
        load_lb=load_lb,
    )


def assess_route(
    route_id: str,
    checkpoints: Sequence[WeatherCheckpoint],
    *,
    load_lb: float,
    duration_minutes: float,
) -> RouteAssessment:
    """Assess a route from its origin to its destination in cumulative miles."""
    if len(checkpoints) < 2 or checkpoints[0].mile != 0:
        raise ValueError("Checkpoints must include the origin at mile 0 and a destination")
    if not isfinite(duration_minutes) or duration_minutes <= 0:
        raise ValueError("duration_minutes must be finite and positive")

    scored = []
    for checkpoint in checkpoints:
        _require_nonnegative(checkpoint.mile, "checkpoint mile")
        risk = classify_checkpoint(checkpoint, load_lb=load_lb)
        scored.append(ScoredCheckpoint(mile=checkpoint.mile, risk=risk))

    miles_by_risk = {risk: 0.0 for risk in RiskLevel}
    for start, end in pairwise(scored):
        segment_miles = end.mile - start.mile
        if segment_miles <= 0:
            raise ValueError("Checkpoint miles must increase strictly")
        miles_by_risk[max(start.risk, end.risk)] += segment_miles

    weighted_risk = fsum(risk * miles for risk, miles in miles_by_risk.items())
    return RouteAssessment(
        route_id=route_id,
        checkpoints=tuple(scored),
        miles_by_risk=miles_by_risk,
        average_risk=weighted_risk / scored[-1].mile,
        duration_minutes=duration_minutes,
    )


def _recommendation_key(route: RouteAssessment) -> tuple[float, float, float, float]:
    return (
        route.miles_by_risk[RiskLevel.SEVERE],
        route.miles_by_risk[RiskLevel.HIGH],
        route.average_risk,
        route.duration_minutes,
    )


def recommend_route(routes: Iterable[RouteAssessment]) -> RouteAssessment | None:
    eligible = (route for route in routes if route.is_eligible)
    return min(eligible, key=_recommendation_key, default=None)
