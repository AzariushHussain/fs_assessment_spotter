from math import inf, nan
from unittest import TestCase

from .risk import (
    RiskLevel,
    WeatherCheckpoint,
    assess_route,
    classify_checkpoint,
    recommend_route,
)


def checkpoint(mile=0, *, wind=0, rain=0, snow=0):
    return WeatherCheckpoint(mile, wind, rain, snow)


class CheckpointRiskTests(TestCase):
    def test_wind_speed_boundaries(self):
        cases = (
            (24.99, RiskLevel.LOW),
            (25, RiskLevel.MODERATE),
            (34.99, RiskLevel.MODERATE),
            (35, RiskLevel.HIGH),
            (44.99, RiskLevel.HIGH),
            (45, RiskLevel.SEVERE),
            (54.99, RiskLevel.SEVERE),
            (55, RiskLevel.NO_TRAVEL),
        )
        for mph, expected in cases:
            with self.subTest(mph=mph):
                self.assertEqual(
                    classify_checkpoint(checkpoint(wind=mph), load_lb=0), expected
                )

    def test_load_thresholds_are_strict_and_apply_to_the_original_wind_band(self):
        cases = (
            (35, 40_000, RiskLevel.HIGH),
            (35, 40_001, RiskLevel.SEVERE),
            (44.99, 45_000, RiskLevel.SEVERE),
            (45, 30_000, RiskLevel.SEVERE),
            (45, 30_001, RiskLevel.NO_TRAVEL),
            (55, 30_000, RiskLevel.NO_TRAVEL),
        )
        for mph, weight, expected in cases:
            with self.subTest(mph=mph, load_lb=weight):
                self.assertEqual(
                    classify_checkpoint(checkpoint(wind=mph), load_lb=weight), expected
                )

    def test_rain_boundaries(self):
        cases = (
            (0.09, RiskLevel.LOW),
            (0.10, RiskLevel.MODERATE),
            (0.25, RiskLevel.HIGH),
            (0.50, RiskLevel.SEVERE),
            (1.00, RiskLevel.SEVERE),
            (1.01, RiskLevel.NO_TRAVEL),
        )
        for rate, expected in cases:
            with self.subTest(inches_per_hour=rate):
                self.assertEqual(
                    classify_checkpoint(checkpoint(rain=rate), load_lb=0), expected
                )

    def test_snow_boundaries(self):
        cases = (
            (0.49, RiskLevel.LOW),
            (0.5, RiskLevel.MODERATE),
            (1.0, RiskLevel.HIGH),
            (2.0, RiskLevel.SEVERE),
            (3.0, RiskLevel.SEVERE),
            (3.01, RiskLevel.NO_TRAVEL),
        )
        for rate, expected in cases:
            with self.subTest(inches_per_hour=rate):
                self.assertEqual(
                    classify_checkpoint(checkpoint(snow=rate), load_lb=0), expected
                )

    def test_highest_weather_risk_wins(self):
        risk = classify_checkpoint(checkpoint(wind=35, rain=0.25, snow=2.5), load_lb=0)

        self.assertEqual(risk, RiskLevel.SEVERE)

    def test_invalid_weather_and_load_are_rejected(self):
        for sample, load_lb in (
            (checkpoint(wind=-1), 0),
            (checkpoint(rain=nan), 0),
            (checkpoint(snow=inf), 0),
            (checkpoint(), -1),
        ):
            with self.subTest(sample=sample, load_lb=load_lb), self.assertRaises(ValueError):
                classify_checkpoint(sample, load_lb=load_lb)


class RouteAssessmentTests(TestCase):
    def test_route_mileage_uses_the_higher_endpoint_and_actual_segment_length(self):
        route = assess_route(
            "i-80",
            [
                checkpoint(0),
                checkpoint(25, wind=25),
                checkpoint(50, wind=35),
                checkpoint(60, wind=45),
            ],
            load_lb=0,
            duration_minutes=70,
        )

        self.assertEqual(
            [(point.mile, point.risk) for point in route.checkpoints],
            [
                (0, RiskLevel.LOW),
                (25, RiskLevel.MODERATE),
                (50, RiskLevel.HIGH),
                (60, RiskLevel.SEVERE),
            ],
        )
        self.assertEqual(
            route.miles_by_risk,
            {
                RiskLevel.LOW: 0,
                RiskLevel.MODERATE: 25,
                RiskLevel.HIGH: 25,
                RiskLevel.SEVERE: 10,
                RiskLevel.NO_TRAVEL: 0,
            },
        )
        self.assertAlmostEqual(route.average_risk, 1.75)
        self.assertTrue(route.is_eligible)

    def test_invalid_checkpoint_distances_and_travel_times_are_rejected(self):
        cases = (
            ([checkpoint(0)], 50),
            ([checkpoint(5), checkpoint(25)], 50),
            ([checkpoint(0), checkpoint(25), checkpoint(25)], 50),
            ([checkpoint(0), checkpoint(25), checkpoint(10)], 50),
            ([checkpoint(0), checkpoint(inf)], 50),
            ([checkpoint(0), checkpoint(25)], 0),
        )
        for checkpoints, duration in cases:
            with self.subTest(checkpoints=checkpoints, duration=duration):
                with self.assertRaises(ValueError):
                    assess_route("invalid", checkpoints, load_lb=0, duration_minutes=duration)


class RouteRecommendationTests(TestCase):
    def test_severe_miles_take_priority_over_high_miles_and_travel_time(self):
        severe = assess_route(
            "severe", [checkpoint(0), checkpoint(90), checkpoint(100, wind=45)],
            load_lb=0, duration_minutes=90,
        )
        high = assess_route(
            "high", [checkpoint(0, wind=35), checkpoint(100, wind=35)],
            load_lb=0, duration_minutes=120,
        )

        self.assertIs(recommend_route([severe, high]), high)

    def test_high_miles_take_priority_over_average_risk_and_travel_time(self):
        more_high = assess_route(
            "more-high", [checkpoint(0), checkpoint(80), checkpoint(100, wind=35)],
            load_lb=0, duration_minutes=90,
        )
        less_high = assess_route(
            "less-high",
            [checkpoint(0, wind=25), checkpoint(90, wind=25), checkpoint(100, wind=35)],
            load_lb=0, duration_minutes=120,
        )

        self.assertGreater(less_high.average_risk, more_high.average_risk)
        self.assertIs(recommend_route([more_high, less_high]), less_high)

    def test_average_risk_breaks_mileage_ties_before_time(self):
        moderate = assess_route(
            "moderate", [checkpoint(0, wind=25), checkpoint(100)],
            load_lb=0, duration_minutes=90,
        )
        low = assess_route(
            "low", [checkpoint(0), checkpoint(100)], load_lb=0, duration_minutes=120,
        )

        self.assertIs(recommend_route([moderate, low]), low)

    def test_different_risk_profiles_with_equal_averages_go_to_time(self):
        slower = assess_route(
            "35-mile",
            [checkpoint(0, wind=35), checkpoint(10, wind=25), checkpoint(11), checkpoint(35)],
            load_lb=0,
            duration_minutes=90,
        )
        faster = assess_route(
            "50-mile",
            [checkpoint(0, wind=35), checkpoint(10, wind=25), checkpoint(20), checkpoint(50)],
            load_lb=0,
            duration_minutes=60,
        )

        self.assertEqual(slower.average_risk, faster.average_risk)
        self.assertIs(recommend_route([slower, faster]), faster)

    def test_time_breaks_equal_risk_and_exact_ties_keep_input_order(self):
        checkpoints = [checkpoint(0), checkpoint(100)]
        slow = assess_route("slow", checkpoints, load_lb=0, duration_minutes=120)
        fast = assess_route("fast", checkpoints, load_lb=0, duration_minutes=100)
        fast_tie = assess_route("fast-tie", checkpoints, load_lb=0, duration_minutes=100)

        self.assertIs(recommend_route([slow, fast, fast_tie]), fast)

    def test_no_travel_at_destination_excludes_the_route(self):
        blocked = assess_route(
            "blocked", [checkpoint(0), checkpoint(25), checkpoint(30, wind=55)],
            load_lb=0, duration_minutes=35,
        )
        eligible = assess_route(
            "eligible", [checkpoint(0), checkpoint(40, wind=45)],
            load_lb=0, duration_minutes=50,
        )

        self.assertEqual(blocked.miles_by_risk[RiskLevel.NO_TRAVEL], 5)
        self.assertFalse(blocked.is_eligible)
        self.assertIs(recommend_route([blocked, eligible]), eligible)
        self.assertIsNone(recommend_route([blocked]))
        self.assertIsNone(recommend_route([]))
