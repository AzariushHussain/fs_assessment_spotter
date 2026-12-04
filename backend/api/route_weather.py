from dataclasses import asdict
from datetime import UTC, datetime
from itertools import chain

from .open_meteo import ForecastPoint, forecast_at_checkpoints
from .risk import WeatherCheckpoint, assess_route, classify_checkpoint, recommend_route


def _forecast_points(route):
    return [
        ForecastPoint(
            latitude=checkpoint["latitude"],
            longitude=checkpoint["longitude"],
            eta=datetime.fromisoformat(checkpoint["eta"]),
        )
        for checkpoint in route["checkpoints"]
    ]


def _score_route(route, readings, load_lb):
    weather_checkpoints = [
        WeatherCheckpoint(mile=checkpoint["mile"], **asdict(reading))
        if reading is not None else None
        for checkpoint, reading in zip(route["checkpoints"], readings, strict=True)
    ]
    available = [point for point in weather_checkpoints if point is not None]
    if len(available) == len(weather_checkpoints):
        assessment = assess_route(
            route["id"], available, load_lb=load_lb, duration_minutes=route["duration_minutes"]
        )
        risks = [checkpoint.risk for checkpoint in assessment.checkpoints]
        summary = {
            "miles_by_risk": {
                risk.name.lower(): miles for risk, miles in assessment.miles_by_risk.items()
            },
            "average_risk": assessment.average_risk,
            "is_eligible": assessment.is_eligible,
        }
    else:
        assessment = summary = None
        risks = [
            classify_checkpoint(point, load_lb=load_lb) if point is not None else None
            for point in weather_checkpoints
        ]

    checkpoints = [
        {
            **checkpoint,
            "weather": asdict(reading) if reading is not None else None,
            "risk": risk.name.lower() if risk is not None else None,
        }
        for checkpoint, reading, risk in zip(route["checkpoints"], readings, risks, strict=True)
    ]
    return {
        **route,
        "checkpoints": checkpoints,
        "weather_status": "complete" if assessment is not None else "incomplete",
        "risk_summary": summary,
    }, assessment


def score_route_options(routes, *, load_lb):
    points_by_route = [_forecast_points(route) for route in routes]
    forecasts = forecast_at_checkpoints(chain.from_iterable(points_by_route), now=datetime.now(UTC))

    scored_routes = []
    assessments = []
    for route, points in zip(routes, points_by_route, strict=True):
        scored_route, assessment = _score_route(
            route, [forecasts.get(point) for point in points], load_lb
        )
        scored_routes.append(scored_route)
        if assessment is not None:
            assessments.append(assessment)

    recommended = recommend_route(assessments)
    return scored_routes, recommended.route_id if recommended is not None else None
