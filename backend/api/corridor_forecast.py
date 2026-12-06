from datetime import timedelta

from .checkpoints import METERS_PER_MILE, sample_checkpoints
from .open_meteo import ForecastPoint
from .risk import classify_weather


FORECAST_HOUR_COUNT = 49
CORRIDOR_SPACING_MILES = 10
POINTS_PER_ROUTE = 60


def corridor_forecast_points(routes, start_time):
    locations = {}
    for route in routes:
        points = route["checkpoints"]
        if points[1]["mile"] > CORRIDOR_SPACING_MILES:
            points = sample_checkpoints(
                route["geometry"]["coordinates"],
                route_meters=route["distance_miles"] * METERS_PER_MILE,
                duration_seconds=route["duration_minutes"] * 60,
                departure_time=start_time,
                interval_miles=CORRIDOR_SPACING_MILES,
            )
        if len(points) > POINTS_PER_ROUTE:
            last_index = len(points) - 1
            points = [
                points[round(index * last_index / (POINTS_PER_ROUTE - 1))]
                for index in range(POINTS_PER_ROUTE)
            ]
        for point in points:
            locations[(round(point["latitude"], 5), round(point["longitude"], 5))] = None

    return hourly_corridor_points(locations, start_time)


def hourly_corridor_points(locations, start_time):
    hours = [start_time + timedelta(hours=offset) for offset in range(FORECAST_HOUR_COUNT)]
    return {
        (latitude, longitude): [ForecastPoint(latitude, longitude, hour) for hour in hours]
        for latitude, longitude in locations
    }


def describe_corridor_forecast(points_by_location, readings, *, start_time, load_lb):
    samples = []
    for (latitude, longitude), points in points_by_location.items():
        risks = []
        for point in points:
            weather = readings.get(point)
            risk = None if weather is None else int(classify_weather(
                weather.wind_mph, weather.rain_in_per_hour, weather.snow_in_per_hour,
                load_lb=load_lb,
            ))
            risks.append(risk)
        samples.append({"latitude": latitude, "longitude": longitude, "risk_by_hour": risks})
    return {
        "start_time": start_time.isoformat(timespec="seconds"),
        "hour_count": FORECAST_HOUR_COUNT,
        "points": samples,
    }
