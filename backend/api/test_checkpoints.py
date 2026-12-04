from datetime import UTC, datetime
from unittest import TestCase

from .checkpoints import METERS_PER_MILE, RouteProgress, sample_checkpoints


DEPARTURE = datetime(2027, 1, 15, 16, 30, tzinfo=UTC)


class CheckpointSamplingTests(TestCase):
    def test_each_supported_interval_keeps_the_endpoints(self):
        cases = (
            (10, [0, 10, 20, 30, 40, 50, 60]),
            (25, [0, 25, 50, 60]),
            (50, [0, 50, 60]),
        )
        for interval, expected_miles in cases:
            with self.subTest(interval=interval):
                checkpoints = sample_checkpoints(
                    [(0, 0), (1, 0)],
                    route_meters=60 * METERS_PER_MILE,
                    duration_seconds=3_600,
                    departure_time=DEPARTURE,
                    interval_miles=interval,
                )

                self.assertEqual([point["mile"] for point in checkpoints], expected_miles)
                self.assertEqual(checkpoints[0], {
                    "mile": 0, "longitude": 0, "latitude": 0, "eta": "2027-01-15T16:30:00+00:00",
                })
                self.assertEqual(checkpoints[-1], {
                    "mile": 60, "longitude": 1, "latitude": 0, "eta": "2027-01-15T17:30:00+00:00",
                })

    def test_short_and_exact_multiple_routes_have_one_destination(self):
        for distance, expected_miles in ((5, [0, 5]), (50, [0, 25, 50])):
            with self.subTest(distance=distance):
                checkpoints = sample_checkpoints(
                    [(0, 0), (1, 0)],
                    route_meters=distance * METERS_PER_MILE,
                    duration_seconds=3_600,
                    departure_time=DEPARTURE,
                    interval_miles=25,
                )
                self.assertEqual([point["mile"] for point in checkpoints], expected_miles)

    def test_interpolation_follows_the_bend_instead_of_the_origin_destination_line(self):
        checkpoints = sample_checkpoints(
            [(0, 0), (1, 0), (1, 1)],
            route_meters=100 * METERS_PER_MILE,
            duration_seconds=7_200,
            departure_time=DEPARTURE,
            interval_miles=25,
        )

        self.assertAlmostEqual(checkpoints[1]["longitude"], 0.5)
        self.assertAlmostEqual(checkpoints[1]["latitude"], 0)
        self.assertAlmostEqual(checkpoints[2]["longitude"], 1)
        self.assertAlmostEqual(checkpoints[2]["latitude"], 0)
        self.assertAlmostEqual(checkpoints[3]["longitude"], 1)
        self.assertAlmostEqual(checkpoints[3]["latitude"], 0.5)

    def test_eta_uses_cumulative_provider_time(self):
        checkpoints = sample_checkpoints(
            [(0, 0), (1, 0), (2, 0)],
            route_meters=60 * METERS_PER_MILE,
            duration_seconds=3_600,
            departure_time=DEPARTURE,
            interval_miles=25,
            progress=(
                RouteProgress(0, 0, 0),
                RouteProgress(1, 25 * METERS_PER_MILE, 1_800),
                RouteProgress(2, 60 * METERS_PER_MILE, 3_600),
            ),
        )

        self.assertEqual(checkpoints[1]["longitude"], 1)
        self.assertEqual(checkpoints[1]["eta"], "2027-01-15T17:00:00+00:00")
        self.assertEqual(checkpoints[2]["eta"], "2027-01-15T17:21:25+00:00")

    def test_date_line_crossing_uses_the_short_longitude_change(self):
        checkpoints = sample_checkpoints(
            [(179, 0), (-179, 0)],
            route_meters=20 * METERS_PER_MILE,
            duration_seconds=1_200,
            departure_time=DEPARTURE,
            interval_miles=10,
        )

        self.assertAlmostEqual(abs(checkpoints[1]["longitude"]), 180)
