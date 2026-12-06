import json
from datetime import UTC, datetime
from gzip import compress
from http.client import IncompleteRead
from io import BytesIO, StringIO
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, SimpleTestCase, override_settings

from .checkpoints import METERS_PER_MILE
from .test_open_meteo import NOW, forecast_document


ORIGIN = (-122.6754, 45.5166)
WAYPOINT = (-122.7, 46.2)
DESTINATION = (-122.3321, 47.6062)
ORIGIN_MATCH = {
    "results": [{
        "title": "Portland, OR, USA",
        "position": {"type": "Point", "coordinates": [-122.68, 45.52]},
        "accessPoints": [
            {
                "position": {"type": "Point", "coordinates": ORIGIN},
                "preferredRouting": True,
            }
        ],
    }]
}
DESTINATION_MATCH = {
    "results": [{
        "title": "Seattle, WA, USA",
        "position": {"type": "Point", "coordinates": DESTINATION},
    }]
}
QUERY = {
    "origin": "Portland, OR",
    "destination": "Seattle, WA",
    "departure_time": "2027-01-15T08:30:00-08:00",
}


def route(*legs, meters=160_000, seconds=9_600):
    return {
        "summary": {"lengthInMeters": meters, "travelTimeInSeconds": seconds},
        "legs": [
            {"points": [{"longitude": lon, "latitude": lat} for lon, lat in points]}
            for points in legs
        ],
    }


def weather_route(waypoint, seconds):
    sample = route([ORIGIN, waypoint, DESTINATION], meters=50 * METERS_PER_MILE, seconds=seconds)
    sample["progress"] = [
        {"pointIndex": 0, "distanceInMeters": 0, "travelTimeInSeconds": 0},
        {
            "pointIndex": 1,
            "distanceInMeters": 25 * METERS_PER_MILE,
            "travelTimeInSeconds": seconds / 2,
        },
        {
            "pointIndex": 2,
            "distanceInMeters": 50 * METERS_PER_MILE,
            "travelTimeInSeconds": seconds,
        },
    ]
    return sample


def response_body(payload, *, compressed=False):
    body = json.dumps(payload).encode("utf-8")
    response = BytesIO(compress(body) if compressed else body)
    response.headers = {"Content-Encoding": "gzip"} if compressed else {}
    return response


@override_settings(TOMTOM_API_KEY="test-key")
class RouteOptionsTests(SimpleTestCase):
    def setUp(self):
        self.urlopen = self.enterContext(patch("api.tomtom.urlopen"))

    def request_routes(self, provider_response, **query):
        self.urlopen.side_effect = [
            response_body(ORIGIN_MATCH),
            response_body(DESTINATION_MATCH),
            provider_response,
        ]
        return self.client.get("/api/routes/", {**QUERY, **query})

    def test_geocodes_and_returns_three_truck_options_at_requested_time(self):
        response = self.request_routes(response_body({
            "routes": [
                route([ORIGIN, WAYPOINT], [WAYPOINT, DESTINATION]),
                route([ORIGIN, (-122.0, 46.3), DESTINATION]),
                route([ORIGIN, (-123.5, 46.3), DESTINATION]),
            ]
        }, compressed=True))

        self.assertEqual(response.status_code, 200)
        origin_request, destination_request, route_request = [
            call.args[0] for call in self.urlopen.call_args_list
        ]
        origin_url = urlsplit(origin_request.full_url)
        self.assertEqual(origin_url.netloc, "api.tomtom.com")
        self.assertEqual(origin_url.path, "/maps/orbis/places/geocode")
        self.assertEqual(parse_qs(origin_url.query), {
            "query": ["Portland, OR"], "maxResults": ["1"],
        })
        headers = {name.lower(): value for name, value in origin_request.header_items()}
        self.assertEqual(headers["tomtom-api-key"], "test-key")
        self.assertEqual(headers["tomtom-api-version"], "2")
        self.assertEqual(headers["attributes"], "results(title,position,accessPoints)")
        self.assertEqual(
            parse_qs(urlsplit(destination_request.full_url).query)["query"], ["Seattle, WA"]
        )
        self.assertEqual(route_request.get_header("Accept-encoding"), "gzip")
        route_url = urlsplit(route_request.full_url)
        self.assertEqual(route_url.netloc, "api.tomtom.com")
        self.assertEqual(
            route_url.path,
            "/routing/1/calculateRoute/45.5166000,-122.6754000:47.6062000,-122.3321000/json",
        )
        self.assertEqual(parse_qs(route_url.query), {
            "departAt": ["2027-01-15T16:30:00+00:00"],
            "travelMode": ["truck"],
            "vehicleCommercial": ["true"],
            "maxAlternatives": ["2"],
            "routeRepresentation": ["polyline"],
            "extendedRouteRepresentation": ["distance", "travelTime"],
            "sectionType": ["travelMode"],
            "key": ["test-key"],
        })
        data = response.json()
        self.assertEqual(data["checkpoint_interval_miles"], 25)
        self.assertEqual(data["origin"]["label"], "Portland, OR, USA")
        self.assertEqual(data["destination"]["label"], "Seattle, WA, USA")
        self.assertEqual(
            [route["id"] for route in data["routes"]],
            ["route-1", "route-2", "route-3"],
        )
        primary = data["routes"][0]
        self.assertAlmostEqual(primary["distance_miles"], 99.419390758)
        self.assertEqual(primary["duration_minutes"], 160)
        self.assertEqual(primary["checkpoint_timing"], "distance_proportional")
        self.assertEqual(
            [point["mile"] for point in primary["checkpoints"]],
            [0, 25, 50, 75, primary["distance_miles"]],
        )
        self.assertEqual(primary["geometry"], {
            "type": "LineString",
            "coordinates": [[-122.6754, 45.5166], [-122.7, 46.2], [-122.3321, 47.6062]],
        })
        self.assertNotIn("recommended_route_id", data)
        self.assertNotIn("test-key", response.content.decode())

    @patch("api.open_meteo.urlopen")
    def test_weather_scoring_recommends_an_eligible_route_with_complete_data(self, meteo):
        def sample_weather(request, *, timeout):
            query = parse_qs(urlsplit(request.full_url).query)
            start = datetime.fromisoformat(query["start_hour"][0]).replace(tzinfo=UTC)
            end = datetime.fromisoformat(query["end_hour"][0]).replace(tzinfo=UTC)
            hours = int((end - start).total_seconds() // 3600) + 1
            midpoint_winds = {46.2: 45, 46.3: 10, 46.4: None}
            return response_body([
                forecast_document(start, [midpoint_winds.get(float(latitude), 10)] * hours)
                for latitude in query["latitude"][0].split(",")
            ])

        meteo.side_effect = sample_weather
        options = [
            weather_route((-122.7, 46.2), 3_600),
            weather_route((-122.0, 46.3), 10_800),
            weather_route((-123.5, 46.4), 5_400),
        ]
        with patch("api.route_weather.datetime", wraps=datetime) as clock:
            clock.now.return_value = NOW
            response = self.request_routes(response_body({"routes": options}), load_lb=30_001)

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["load_lb"], 30_001)
        self.assertEqual(data["recommended_route_id"], "route-2")
        blocked, eligible, incomplete = data["routes"]
        self.assertEqual(blocked["checkpoints"][1]["risk"], "no_travel")
        self.assertFalse(blocked["risk_summary"]["is_eligible"])
        self.assertEqual(blocked["risk_summary"]["miles_by_risk"]["no_travel"], 50)
        self.assertEqual(eligible["weather_status"], "complete")
        self.assertEqual(eligible["checkpoints"][1]["weather"]["wind_mph"], 10)
        self.assertEqual(eligible["risk_summary"]["miles_by_risk"]["low"], 50)
        self.assertTrue(eligible["risk_summary"]["is_eligible"])
        self.assertNotIn("forecast", data)
        self.assertEqual(incomplete["weather_status"], "incomplete")
        self.assertIsNone(incomplete["risk_summary"])
        self.assertEqual(incomplete["checkpoints"][0]["risk"], "low")
        self.assertIsNone(incomplete["checkpoints"][1]["weather"])
        self.assertIsNone(incomplete["checkpoints"][1]["risk"])
        meteo.assert_called_once()

    @patch("api.open_meteo.urlopen")
    def test_corridor_hours_share_a_weather_batch_and_keep_eta_ranking(self, meteo):
        def sample_weather(request, *, timeout):
            query = parse_qs(urlsplit(request.full_url).query)
            start = datetime.fromisoformat(query["start_hour"][0]).replace(tzinfo=UTC)
            end = datetime.fromisoformat(query["end_hour"][0]).replace(tzinfo=UTC)
            hours = int((end - start).total_seconds() // 3600) + 1
            self.assertEqual(hours, 50)
            wind = [10] * hours
            wind[0] = 45
            wind[48] = 35
            return response_body([
                forecast_document(start, wind) for _ in query["latitude"][0].split(",")
            ])

        meteo.side_effect = sample_weather
        sample = weather_route(WAYPOINT, 3_600)
        with patch("api.route_weather.datetime", wraps=datetime) as clock:
            clock.now.return_value = NOW
            response = self.request_routes(
                response_body({"routes": [sample]}), load_lb=30_001, include_forecast=1
            )

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["recommended_route_id"], "route-1")
        self.assertTrue(data["routes"][0]["risk_summary"]["is_eligible"])
        forecast = data["forecast"]
        self.assertEqual(forecast["start_time"], NOW.isoformat())
        self.assertEqual(forecast["hour_count"], 49)
        self.assertGreater(len(forecast["points"]), len(data["routes"][0]["checkpoints"]))
        for point in forecast["points"]:
            self.assertEqual(len(point["risk_by_hour"]), 49)
            self.assertEqual(point["risk_by_hour"][0], 4)
            self.assertEqual(point["risk_by_hour"][48], 2)
        meteo.assert_called_once()

    @patch("api.open_meteo.urlopen", side_effect=URLError("Forecast unavailable"))
    def test_forecast_failure_returns_route_geometry_and_no_recommendation(self, meteo):
        sample = route([ORIGIN, DESTINATION])
        with patch("api.route_weather.datetime", wraps=datetime) as clock:
            clock.now.return_value = NOW
            response = self.request_routes(response_body({"routes": [sample]}), load_lb=0)

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIsNone(data["recommended_route_id"])
        option = data["routes"][0]
        self.assertEqual(option["weather_status"], "incomplete")
        self.assertEqual(option["geometry"]["coordinates"], [list(ORIGIN), list(DESTINATION)])
        self.assertTrue(all(checkpoint["weather"] is None for checkpoint in option["checkpoints"]))
        meteo.assert_called_once()

    @patch("api.open_meteo.urlopen")
    def test_browser_submits_weather_for_the_signed_trip_without_a_server_fetch(self, meteo):
        self.client = Client(enforce_csrf_checks=True)
        sample = weather_route(WAYPOINT, 3_600)
        with patch("api.route_weather.datetime", wraps=datetime) as clock:
            clock.now.return_value = NOW
            response = self.request_routes(
                response_body({"routes": [sample]}),
                load_lb=30_001, include_forecast=1, weather_source="browser",
            )

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIn("geometry", data["routes"][0])
        weather = data["weather_request"]
        self.assertEqual(len(weather["urls"]), 1)
        url = urlsplit(weather["urls"][0])
        self.assertEqual(url.netloc, "api.open-meteo.com")
        query = parse_qs(url.query)
        forecast = [forecast_document(NOW, [10] * 50) for _ in query["latitude"][0].split(",")]
        body = {"plan": weather["plan"], "batches": [forecast]}
        endpoint = "/api/routes/weather/"
        headers = {"X-CSRFToken": weather["csrf_token"]}

        denied = self.client.post(endpoint, body, content_type="application/json")
        self.assertEqual(denied.status_code, 403)
        tampered = self.client.post(
            endpoint, {**body, "plan": body["plan"] + "x"},
            content_type="application/json", headers=headers,
        )
        self.assertEqual(tampered.status_code, 400)

        scored = self.client.post(endpoint, body, content_type="application/json", headers=headers)
        self.assertEqual(scored.status_code, 200)
        result = scored.json()
        self.assertEqual(result["recommended_route_id"], "route-1")
        self.assertEqual(result["routes"][0]["weather_status"], "complete")
        self.assertEqual(result["forecast"]["hour_count"], 49)
        self.assertTrue(all(point["risk_by_hour"] == [0] * 49 for point in result["forecast"]["points"]))

        unavailable = self.client.post(
            endpoint, {**body, "batches": [None]}, content_type="application/json", headers=headers,
        )
        self.assertEqual(unavailable.status_code, 200)
        self.assertIsNone(unavailable.json()["recommended_route_id"])
        self.assertEqual(unavailable.json()["routes"][0]["weather_status"], "incomplete")
        meteo.assert_not_called()

    def test_checkpoint_progress_indexes_align_across_a_shared_leg_endpoint(self):
        sample = route([ORIGIN, WAYPOINT], [WAYPOINT, DESTINATION],
                       meters=60 * METERS_PER_MILE, seconds=3_600)
        sample["progress"] = [
            {"pointIndex": 0, "distanceInMeters": 0, "travelTimeInSeconds": 0},
            {"pointIndex": 1, "distanceInMeters": 10 * METERS_PER_MILE, "travelTimeInSeconds": 900},
            {"pointIndex": 3, "distanceInMeters": 60 * METERS_PER_MILE, "travelTimeInSeconds": 3_600},
        ]
        response = self.request_routes(
            response_body({"routes": [sample]}), checkpoint_interval_miles=10
        )

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["checkpoint_interval_miles"], 10)
        option = data["routes"][0]
        self.assertEqual(option["checkpoint_timing"], "tomtom_progress")
        self.assertEqual(option["checkpoints"][1], {
            "mile": 10,
            "longitude": WAYPOINT[0],
            "latitude": WAYPOINT[1],
            "eta": "2027-01-15T16:45:00+00:00",
        })
        self.assertEqual(option["checkpoints"][-1]["eta"], "2027-01-15T17:30:00+00:00")

    def test_invalid_provider_progress_uses_labeled_route_total_fallback(self):
        sample = route([ORIGIN, DESTINATION])
        sample["progress"] = [
            {"pointIndex": 0, "distanceInMeters": 0, "travelTimeInSeconds": 0},
            {"pointIndex": 3, "distanceInMeters": 160_000, "travelTimeInSeconds": 9_600},
        ]
        response = self.request_routes(
            response_body({"routes": [sample]}), checkpoint_interval_miles=50
        )

        self.assertEqual(response.status_code, 200)
        option = response.json()["routes"][0]
        self.assertEqual(option["checkpoint_timing"], "distance_proportional")
        self.assertEqual([point["mile"] for point in option["checkpoints"][:-1]], [0, 50])

    def test_unsupported_truck_segments_and_duplicate_shapes_leave_fewer_options(self):
        usable = route([ORIGIN, WAYPOINT, DESTINATION])
        restricted = route([ORIGIN, DESTINATION])
        restricted["sections"] = [{"sectionType": "TRAVEL_MODE", "travelMode": "other"}]
        response = self.request_routes(response_body({
            "routes": [restricted, usable, usable],
        }))

        self.assertEqual(response.status_code, 200)
        self.assertEqual([option["id"] for option in response.json()["routes"]], ["route-1"])

    def test_no_route_found_response_returns_empty_options(self):
        body = response_body({"detailedError": {"code": "NO_ROUTE_FOUND"}}, compressed=True)
        error = HTTPError(
            "https://api.tomtom.com/routing/",
            400,
            "No route found",
            body.headers,
            body,
        )
        response = self.request_routes(error)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["routes"], [])

    def test_missing_address_match_is_reported(self):
        self.urlopen.side_effect = [response_body({"results": []})]
        response = self.client.get("/api/routes/", QUERY)

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["error"], "Origin could not be located.")
        self.urlopen.assert_called_once()

    def test_invalid_input_stops_before_requesting_tomtom(self):
        for overrides in (
            {"origin": " "},
            {"destination": "A" * 257},
            {"departure_time": "2027-01-15T08:30:00"},
            {"departure_time": "invalid"},
            {"checkpoint_interval_miles": "0"},
            {"checkpoint_interval_miles": "12"},
            {"load_lb": "-1"},
            {"load_lb": "NaN"},
            {"load_lb": ""},
            {"include_forecast": "1"},
            {"include_forecast": "yes", "load_lb": "1"},
        ):
            with self.subTest(overrides=overrides):
                response = self.client.get("/api/routes/", {**QUERY, **overrides})
                self.assertEqual(response.status_code, 400)

        self.urlopen.assert_not_called()

    @override_settings(TOMTOM_API_KEY="")
    def test_missing_configuration_returns_service_unavailable(self):
        response = self.client.get("/api/routes/", QUERY)

        self.assertEqual(response.status_code, 503)
        self.urlopen.assert_not_called()

    def test_upstream_error_hides_request_url_and_key(self):
        self.urlopen.side_effect = URLError("https://example.test/?key=test-key")
        response = self.client.get("/api/routes/", QUERY)

        self.assertEqual(response.status_code, 502)
        self.assertNotIn("test-key", response.content.decode())

    def test_interrupted_routing_response_is_retried_once(self):
        cases = ((IncompleteRead(b'{"routes":'), 200), (TimeoutError(), 502))
        for error, expected_status in cases:
            with self.subTest(error=type(error).__name__):
                interrupted = BytesIO()
                interrupted.headers = {}
                interrupted.read = Mock(side_effect=error)
                retry = (
                    response_body({"routes": [route([ORIGIN, DESTINATION])]})
                    if expected_status == 200 else TimeoutError()
                )
                self.urlopen.reset_mock()
                self.urlopen.side_effect = [
                    response_body(ORIGIN_MATCH),
                    response_body(DESTINATION_MATCH),
                    interrupted,
                    retry,
                ]

                response = self.client.get("/api/routes/", QUERY)

                self.assertEqual(response.status_code, expected_status)
                self.assertEqual(self.urlopen.call_count, 4)
                self.assertEqual(self.urlopen.call_args_list[-2], self.urlopen.call_args)

    def test_invalid_geometry_is_reported_as_upstream_error(self):
        response = self.request_routes(response_body({
            "routes": [route([ORIGIN, (-122.3321, 91)])],
        }))

        self.assertEqual(response.status_code, 502)


@override_settings(TOMTOM_API_KEY="test-key")
class TomTomKeyCheckTests(SimpleTestCase):
    def setUp(self):
        self.urlopen = self.enterContext(patch("api.tomtom.urlopen"))

    @override_settings(TOMTOM_API_KEY="")
    def test_missing_key_stops_before_a_provider_call(self):
        with self.assertRaisesMessage(CommandError, "Set TOMTOM_API_KEY"):
            call_command("check_tomtom")

        self.urlopen.assert_not_called()

    def test_denied_access_identifies_the_service_without_exposing_the_key(self):
        cases = (
            ("Geocoding", 401, []),
            ("Routing", 403, [response_body(ORIGIN_MATCH), response_body(DESTINATION_MATCH)]),
        )
        for service, status, preceding_responses in cases:
            with self.subTest(service=service):
                denial = HTTPError(
                    "https://api.tomtom.com/?key=test-key", status, "Denied", {}, BytesIO()
                )
                self.urlopen.side_effect = [*preceding_responses, denial]

                with self.assertRaisesMessage(
                    CommandError, f"TomTom {service} denied access."
                ) as error:
                    call_command("check_tomtom")

                self.assertNotIn("test-key", str(error.exception))

    def test_provider_failure_has_a_separate_message(self):
        self.urlopen.side_effect = URLError("Network unavailable")

        with self.assertRaisesMessage(CommandError, "Could not verify TomTom Geocoding."):
            call_command("check_tomtom")

    def test_success_checks_both_services(self):
        output = StringIO()
        self.urlopen.side_effect = [
            response_body(ORIGIN_MATCH),
            response_body(DESTINATION_MATCH),
            response_body({"routes": [route([ORIGIN, DESTINATION])]}),
        ]

        call_command("check_tomtom", stdout=output)

        self.assertEqual(self.urlopen.call_count, 3)
        self.assertIn("accepted the API key for geocoding and truck routing", output.getvalue())
        self.assertNotIn("test-key", output.getvalue())
