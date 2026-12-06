from dataclasses import asdict
from datetime import UTC, datetime
from itertools import chain

from django.core import signing

from .corridor_forecast import (
    corridor_forecast_points,
    describe_corridor_forecast,
    hourly_corridor_points,
)
from .open_meteo import ForecastPoint, forecast_at_checkpoints, forecast_urls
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


def _all_points(points_by_route, corridor):
    return chain.from_iterable(chain(points_by_route, (corridor or {}).values()))


def _score_routes(routes, *, load_lb, start_time, corridor, batches=None):
    points_by_route = [_forecast_points(route) for route in routes]
    points = _all_points(points_by_route, corridor)
    if batches is None:
        forecasts = forecast_at_checkpoints(points, now=start_time)
    else:
        forecasts = forecast_at_checkpoints(points, now=start_time, fetch_batch=lambda _: next(batches))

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
    result = {
        "load_lb": load_lb,
        "routes": scored_routes,
        "recommended_route_id": recommended.route_id if recommended is not None else None,
    }
    if corridor is not None:
        result["forecast"] = describe_corridor_forecast(
            corridor, forecasts, start_time=start_time, load_lb=load_lb
        )
    return result


def score_route_options(routes, *, load_lb, include_forecast=False):
    start_time = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    corridor = corridor_forecast_points(routes, start_time) if include_forecast else None
    return _score_routes(routes, load_lb=load_lb, start_time=start_time, corridor=corridor)


def prepare_browser_weather(routes, *, load_lb, include_forecast):
    start_time = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    corridor = corridor_forecast_points(routes, start_time) if include_forecast else None
    points = _all_points(map(_forecast_points, routes), corridor)
    urls = forecast_urls(points, now=start_time)
    plan = {
        "routes": [{key: route[key] for key in ("id", "duration_minutes", "checkpoints")} for route in routes],
        "start_time": start_time.isoformat(),
        "corridor": list(corridor) if corridor is not None else None,
        "load_lb": load_lb,
        "batch_count": len(urls),
    }
    return {"urls": urls, "plan": signing.dumps(plan, salt="route-weather", compress=True)}


def score_browser_weather(token, batches):
    plan = signing.loads(token, salt="route-weather", max_age=300)
    if len(batches) != plan["batch_count"]:
        raise ValueError("Forecast batch count does not match the trip.")
    start_time = datetime.fromisoformat(plan["start_time"])
    locations = plan["corridor"]
    corridor = hourly_corridor_points(locations, start_time) if locations is not None else None
    return _score_routes(
        plan["routes"], load_lb=plan["load_lb"], start_time=start_time,
        corridor=corridor, batches=iter(batches),
    )
