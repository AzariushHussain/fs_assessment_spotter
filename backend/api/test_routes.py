import json
from io import BytesIO, StringIO
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, override_settings

from .checkpoints import METERS_PER_MILE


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


def response_body(payload):
    return BytesIO(json.dumps(payload).encode("utf-8"))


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
        }))

        self.assertEqual(response.status_code, 200)
        origin_request, destination_request, route_url = [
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
        route_request = urlsplit(route_url)
        self.assertEqual(route_request.netloc, "api.tomtom.com")
        self.assertEqual(
            route_request.path,
            "/routing/1/calculateRoute/45.5166000,-122.6754000:47.6062000,-122.3321000/json",
        )
        self.assertEqual(parse_qs(route_request.query), {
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
        self.assertNotIn("test-key", response.content.decode())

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
        error = HTTPError(
            "https://api.tomtom.com/routing/",
            400,
            "No route found",
            {},
            response_body({"detailedError": {"code": "NO_ROUTE_FOUND"}}),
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
