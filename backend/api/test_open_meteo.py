import json
from datetime import UTC, datetime, timedelta
from gzip import compress
from io import BytesIO
from unittest import TestCase
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from .open_meteo import ForecastPoint, WeatherReading, forecast_at_checkpoints


NOW = datetime(2027, 1, 15, 15, tzinfo=UTC)
START = datetime(2027, 1, 15, 16, tzinfo=UTC)


def forecast_document(start, wind, *, rain=None, showers=None, snow=None):
    zeros = [0] * len(wind)
    return {
        "hourly_units": {
            "time": "unixtime",
            "wind_speed_10m": "mp/h",
            "rain": "mm",
            "showers": "mm",
            "snowfall": "cm",
        },
        "hourly": {
            "time": [int(start.timestamp()) + 3600 * hour for hour in range(len(wind))],
            "wind_speed_10m": wind,
            "rain": zeros if rain is None else rain,
            "showers": zeros if showers is None else showers,
            "snowfall": zeros if snow is None else snow,
        },
    }


def json_response(payload, *, compressed=False):
    body = json.dumps(payload).encode()
    response = BytesIO(compress(body) if compressed else body)
    response.headers = {"Content-Encoding": "gzip"} if compressed else {}
    return response


class ForecastTests(TestCase):
    @patch("api.open_meteo.urlopen")
    def test_places_share_requests_and_weather_matches_the_eta(self, urlopen):
        half_hour = ForecastPoint(45.52, -122.68, START + timedelta(minutes=30))
        exact_hour = ForecastPoint(45.52, -122.68, START + timedelta(hours=1))
        other_location = ForecastPoint(47.61, -122.33, half_hour.eta)
        urlopen.return_value = json_response([
            forecast_document(
                START, [20, 40, 60], rain=[20, 2.54, 0.1],
                showers=[20, 3.81, 25.3], snow=[20, 2.54, 7.62],
            ),
            forecast_document(START, [15, 25, 35]),
        ], compressed=True)

        readings = forecast_at_checkpoints(
            [half_hour, exact_hour, other_location, half_hour], now=NOW
        )

        urlopen.assert_called_once()
        request = urlopen.call_args.args[0]
        self.assertEqual(request.get_header("Accept-encoding"), "gzip")
        query = parse_qs(urlsplit(request.full_url).query)
        self.assertEqual(query["latitude"], ["45.52,47.61"])
        self.assertEqual(query["longitude"], ["-122.68,-122.33"])
        self.assertEqual(query["start_hour"], ["2027-01-15T16:00"])
        self.assertEqual(query["end_hour"], ["2027-01-15T18:00"])
        self.assertEqual(query["timezone"], ["GMT"])
        self.assertEqual(query["hourly"], ["wind_speed_10m,rain,showers,snowfall"])
        self.assertEqual(readings[half_hour], WeatherReading(30, 0.25, 1))
        self.assertEqual(readings[exact_hour], WeatherReading(40, 1, 3))
        self.assertEqual(readings[other_location], WeatherReading(20, 0, 0))

    @patch("api.open_meteo.urlopen")
    def test_missing_measurements_leave_the_checkpoint_unscored(self, urlopen):
        point = ForecastPoint(45.52, -122.68, START + timedelta(minutes=30))
        urlopen.return_value = json_response(forecast_document(START, [20, 40], snow=[0, None]))

        self.assertEqual(forecast_at_checkpoints([point], now=NOW), {})

    @patch("api.open_meteo.urlopen")
    def test_unexpected_units_and_misaligned_arrays_leave_the_checkpoint_unscored(self, urlopen):
        point = ForecastPoint(45.52, -122.68, START)
        wrong_unit = forecast_document(START, [20, 40])
        wrong_unit["hourly_units"]["snowfall"] = "in"
        misaligned = forecast_document(START, [20, 40], rain=[0])

        for payload in (wrong_unit, misaligned):
            with self.subTest(payload=payload):
                urlopen.return_value = json_response(payload)
                self.assertEqual(forecast_at_checkpoints([point], now=NOW), {})

    @patch("api.open_meteo.urlopen")
    def test_outside_the_forecast_window_skips_the_provider(self, urlopen):
        points = [
            ForecastPoint(45.52, -122.68, NOW - timedelta(days=1)),
            ForecastPoint(45.52, -122.68, NOW + timedelta(days=16)),
        ]

        self.assertEqual(forecast_at_checkpoints(points, now=NOW), {})
        urlopen.assert_not_called()

    @patch("api.open_meteo.LOCATIONS_PER_REQUEST", 1)
    @patch("api.open_meteo.urlopen")
    def test_a_rate_limited_batch_preserves_forecasts_from_other_batches(self, urlopen):
        first = ForecastPoint(45.52, -122.68, START)
        second = ForecastPoint(47.61, -122.33, START)
        urlopen.side_effect = [
            HTTPError("https://api.open-meteo.com/", 429, "Rate limited", {}, BytesIO()),
            json_response(forecast_document(START, [20, 40])),
        ]

        with self.assertLogs("api.open_meteo", level="WARNING") as logs:
            readings = forecast_at_checkpoints([first, second], now=NOW)

        self.assertEqual(readings, {second: WeatherReading(20, 0, 0)})
        self.assertEqual(urlopen.call_count, 2)
        self.assertIn("HTTP 429", logs.output[0])

    @patch("api.open_meteo.urlopen")
    def test_timed_out_download_is_retried_once(self, urlopen):
        point = ForecastPoint(45.52, -122.68, START)
        interrupted = json_response({})
        interrupted.read = Mock(side_effect=TimeoutError)
        urlopen.side_effect = [interrupted, json_response(forecast_document(START, [20, 40]))]

        readings = forecast_at_checkpoints([point], now=NOW)

        self.assertEqual(readings, {point: WeatherReading(20, 0, 0)})
        self.assertEqual(urlopen.call_count, 2)
        self.assertEqual(urlopen.call_args_list[0], urlopen.call_args_list[1])
