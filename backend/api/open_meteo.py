import logging
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from http.client import HTTPException, IncompleteRead
from itertools import batched
from math import isfinite
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zlib import error as ZlibError

from .http import read_response_json


LOGGER = logging.getLogger(__name__)
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
SECONDS_PER_HOUR = 3600
FORECAST_DAYS = 16
LOCATIONS_PER_REQUEST = 50
HOURLY_FIELDS = ("wind_speed_10m", "rain", "showers", "snowfall")


@dataclass(frozen=True)
class ForecastPoint:
    latitude: float
    longitude: float
    eta: datetime


@dataclass(frozen=True)
class WeatherReading:
    wind_mph: float
    rain_in_per_hour: float
    snow_in_per_hour: float


def _hour_string(timestamp):
    return datetime.fromtimestamp(timestamp, UTC).strftime("%Y-%m-%dT%H:%M")


def _read_forecast(request):
    with urlopen(request, timeout=8) as response:
        return read_response_json(response)


def _forecast_url(locations, start_hour, end_hour):
    query = urlencode({
        "latitude": ",".join(str(latitude) for latitude, _ in locations),
        "longitude": ",".join(str(longitude) for _, longitude in locations),
        "hourly": ",".join(HOURLY_FIELDS),
        "wind_speed_unit": "mph",
        "precipitation_unit": "mm",
        "timeformat": "unixtime",
        "timezone": "GMT",
        "start_hour": _hour_string(start_hour),
        "end_hour": _hour_string(end_hour),
    })
    return f"{FORECAST_URL}?{query}"


def _fetch_hourly(url):
    request = Request(url, headers={"Accept-Encoding": "gzip"})
    try:
        try:
            payload = _read_forecast(request)
        except (IncompleteRead, TimeoutError, EOFError):
            payload = _read_forecast(request)
    except HTTPError as error:
        with error:
            LOGGER.warning("Open-Meteo rejected forecast batch with HTTP %d", error.code)
    except (OSError, HTTPException, EOFError, ValueError, ZlibError) as error:
        LOGGER.warning("Open-Meteo forecast batch failed: %s", type(error).__name__)
    else:
        return payload
    return None


def _hourly_rows(payload):
    try:
        units = payload["hourly_units"]
        if (
            units["time"] != "unixtime"
            or units["wind_speed_10m"] not in ("mp/h", "mph")
            or units["rain"] != "mm"
            or units["showers"] != "mm"
            or units["snowfall"] != "cm"
        ):
            return {}

        hourly = payload["hourly"]
        return {
            timestamp: (wind, rain, showers, snowfall)
            for timestamp, wind, rain, showers, snowfall in zip(
                hourly["time"], *(hourly[field] for field in HOURLY_FIELDS), strict=True
            )
            if type(timestamp) is int
        }
    except (KeyError, TypeError, ValueError):
        return {}


def _is_measurement(value):
    try:
        return type(value) in (int, float) and isfinite(value) and value >= 0
    except OverflowError:
        return False


def _sample_hour(rows, hour, arrival):
    before = rows.get(hour)
    after = rows.get(hour + SECONDS_PER_HOUR)
    if before is None or after is None:
        return None

    wind = before[0]
    # Precipitation is reported as the amount in the hour ending at its timestamp.
    next_wind, rain, showers, snowfall = after
    if not all(_is_measurement(value) for value in (wind, rain, showers, snowfall)):
        return None
    if arrival != hour:
        if not _is_measurement(next_wind):
            return None
        fraction = (arrival - hour) / SECONDS_PER_HOUR
        wind += fraction * (next_wind - wind)

    # Round conversion noise at the scoring thresholds, well below forecast precision.
    return WeatherReading(
        wind_mph=round(wind, 9),
        rain_in_per_hour=round(rain / 25.4 + showers / 25.4, 9),
        snow_in_per_hour=round(snowfall / 2.54, 9),
    )


def _forecast_batches(points: Iterable[ForecastPoint], now: datetime):
    midnight = now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    first_hour = int(midnight.timestamp())
    end_of_forecast = first_hour + FORECAST_DAYS * 24 * SECONDS_PER_HOUR

    by_location = defaultdict(list)
    for point in dict.fromkeys(points):
        arrival = point.eta.timestamp()
        hour = int(arrival // SECONDS_PER_HOUR) * SECONDS_PER_HOUR
        if first_hour <= hour and hour + SECONDS_PER_HOUR < end_of_forecast:
            location = (round(point.latitude, 5), round(point.longitude, 5))
            by_location[location].append((point, hour, arrival))

    locations = sorted(by_location, key=lambda location: min(
        hour for _, hour, _ in by_location[location]
    ))
    for batch in batched(locations, LOCATIONS_PER_REQUEST):
        hours = [hour for location in batch for _, hour, _ in by_location[location]]
        url = _forecast_url(batch, min(hours), max(hours) + SECONDS_PER_HOUR)
        yield url, [by_location[location] for location in batch]


def forecast_urls(points, *, now):
    return [url for url, _ in _forecast_batches(points, now)]


def forecast_at_checkpoints(
    points: Iterable[ForecastPoint], *, now: datetime, fetch_batch=_fetch_hourly
) -> dict[ForecastPoint, WeatherReading]:
    """Return readings for checkpoints covered by the hourly forecast."""
    readings = {}
    for url, locations in _forecast_batches(points, now):
        payload = fetch_batch(url)
        forecasts = payload if isinstance(payload, list) else [payload]
        if len(forecasts) != len(locations):
            continue
        for points_at_location, forecast in zip(locations, forecasts, strict=True):
            rows = _hourly_rows(forecast)
            for point, hour, arrival in points_at_location:
                reading = _sample_hour(rows, hour, arrival)
                if reading is not None:
                    readings[point] = reading

    return readings
