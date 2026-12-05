from datetime import UTC, datetime, timedelta
from unittest import TestCase

from .corridor_forecast import (
    FORECAST_HOUR_COUNT,
    POINTS_PER_ROUTE,
    corridor_forecast_points,
    describe_corridor_forecast,
)
from .open_meteo import WeatherReading


START_TIME = datetime(2027, 1, 15, 15, tzinfo=UTC)


def sample_route(distance):
    return {
        "distance_miles": distance,
        "duration_minutes": 100,
        "geometry": {"coordinates": [(0, 0), (1, 0)]},
        "checkpoints": [
            {"mile": 0, "latitude": 0, "longitude": 0},
            {"mile": distance, "latitude": 0, "longitude": 1},
        ],
    }


class CorridorForecastTests(TestCase):
    def test_samples_between_coarse_checkpoints_and_deduplicates_shared_locations(self):
        route = sample_route(60)
        points = corridor_forecast_points([route, route], START_TIME)

        self.assertEqual(len(points), 7)
        self.assertEqual(next(iter(points)), (0, 0))
        self.assertEqual(next(reversed(points)), (0, 1))
        origin = points[(0, 0)]
        self.assertEqual(len(origin), 49)
        self.assertEqual(origin[0].eta, START_TIME)
        self.assertEqual(origin[-1].eta, START_TIME + timedelta(hours=48))

    def test_long_route_sampling_keeps_both_ends(self):
        points = corridor_forecast_points([sample_route(1_000)], START_TIME)

        self.assertEqual(len(points), POINTS_PER_ROUTE)
        self.assertEqual(next(iter(points)), (0, 0))
        self.assertEqual(next(reversed(points)), (0, 1))

    def test_scoring_applies_cargo_weight_and_keeps_missing_hours_null(self):
        origin = (0, 0)
        points = corridor_forecast_points([sample_route(5)], START_TIME)
        readings = {
            points[origin][0]: WeatherReading(45, 0, 0),
            points[origin][-1]: WeatherReading(30, 0, 0),
        }

        result = describe_corridor_forecast(
            points, readings, start_time=START_TIME, load_lb=30_001
        )

        self.assertEqual(result["start_time"], "2027-01-15T15:00:00+00:00")
        self.assertEqual(result["hour_count"], FORECAST_HOUR_COUNT)
        self.assertEqual(result["points"][0]["risk_by_hour"], [4, *([None] * 47), 1])
        self.assertEqual(result["points"][1]["risk_by_hour"], [None] * 49)
