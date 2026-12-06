import json
from datetime import datetime
from gzip import decompress
from http.client import HTTPException, IncompleteRead
from itertools import pairwise
from math import isclose, isfinite
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zlib import error as ZlibError

from .checkpoints import METERS_PER_MILE, RouteProgress, sample_checkpoints


GEOCODE_URL = "https://api.tomtom.com/maps/orbis/places/geocode"
ROUTES_URL = "https://api.tomtom.com/routing/1/calculateRoute"


class TomTomServiceError(Exception):
    """TomTom failed to return a usable response."""


class TomTomAccessError(TomTomServiceError):
    """TomTom refused access to the requested service."""


def _records(value):
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise ValueError("Expected a list of TomTom records")
    return value


def _coordinates(longitude, latitude):
    if not (-180 <= longitude <= 180 and -90 <= latitude <= 90):
        raise ValueError("TomTom returned coordinates outside the valid range")
    return longitude, latitude


def _read_progress(route, point_count, distance, duration):
    try:
        anchors = tuple(
            RouteProgress(
                point["pointIndex"], point["distanceInMeters"], point["travelTimeInSeconds"]
            )
            for point in _records(route.get("progress", []))
        )
        if len(anchors) < 2 or anchors[0] != RouteProgress(0, 0, 0):
            return ()
        end = anchors[-1]
        if (
            end.point_index != point_count - 1
            or not isclose(end.distance_meters, distance, rel_tol=0, abs_tol=1)
            or not isclose(end.elapsed_seconds, duration, rel_tol=0, abs_tol=1)
        ):
            return ()

        # Use the route summary's totals at the destination.
        anchors = (*anchors[:-1], RouteProgress(point_count - 1, distance, duration))
        for start, end in pairwise(anchors):
            if not (
                type(start.point_index) is int
                and type(end.point_index) is int
                and start.point_index < end.point_index
                and start.distance_meters <= end.distance_meters
                and start.elapsed_seconds <= end.elapsed_seconds
            ):
                return ()
    except (KeyError, TypeError, ValueError, OverflowError):
        return ()
    return anchors


def _route_summary(route, departure_time, checkpoint_interval_miles):
    distance = route["summary"]["lengthInMeters"]
    duration = route["summary"]["travelTimeInSeconds"]
    if not all(isfinite(value) and value > 0 for value in (distance, duration)):
        raise ValueError("TomTom returned an invalid route summary")

    raw_coordinates = tuple(
        _coordinates(point["longitude"], point["latitude"])
        for leg in _records(route["legs"])
        for point in _records(leg["points"])
    )
    coordinates = tuple(
        coordinate for index, coordinate in enumerate(raw_coordinates)
        if index == 0 or coordinate != raw_coordinates[index - 1]
    )

    if len(coordinates) < 2:
        raise ValueError("TomTom returned an incomplete route shape")

    summary = {
        "distance_miles": distance / METERS_PER_MILE,
        "duration_minutes": duration / 60,
        "geometry": {"type": "LineString", "coordinates": coordinates},
    }
    if checkpoint_interval_miles is not None:
        progress = _read_progress(route, len(coordinates), distance, duration)
        sample_coordinates = coordinates
        if not progress and len(raw_coordinates) != len(coordinates):
            progress = _read_progress(route, len(raw_coordinates), distance, duration)
            if progress:
                sample_coordinates = raw_coordinates
        summary["checkpoint_timing"] = (
            "tomtom_progress" if progress else "distance_proportional"
        )
        summary["checkpoints"] = sample_checkpoints(
            sample_coordinates,
            route_meters=distance,
            duration_seconds=duration,
            departure_time=departure_time,
            interval_miles=checkpoint_interval_miles,
            progress=progress,
        )
    return summary


def _response_json(response):
    if response.headers.get("Content-Encoding", "").lower() == "gzip":
        return json.loads(decompress(response.read()))
    return json.load(response)


def _error_code(response):
    try:
        return _response_json(response)["detailedError"]["code"]
    except (OSError, HTTPException, EOFError, KeyError, TypeError, ValueError, ZlibError):
        return None


def _read_json(request):
    with urlopen(request, timeout=8) as response:
        return _response_json(response)


def _request(request):
    try:
        try:
            payload = _read_json(request)
        except (IncompleteRead, TimeoutError, EOFError):
            payload = _read_json(request)
    except HTTPError as error:
        with error:
            if error.code in (401, 403):
                raise TomTomAccessError("TomTom denied access") from None
            if error.code in (400, 404) and _error_code(error) in (
                "NO_ROUTE_FOUND", "MAP_MATCHING_FAILURE"
            ):
                return {"routes": []}
        raise TomTomServiceError("TomTom request failed") from None
    except (OSError, HTTPException, EOFError, ValueError, ZlibError):
        raise TomTomServiceError("TomTom request failed") from None

    if not isinstance(payload, dict):
        raise TomTomServiceError("TomTom returned an invalid response")
    return payload


class TomTomClient:
    def __init__(self, api_key: str):
        self.api_key = api_key

    def geocode(self, query: str):
        parameters = urlencode({"query": query, "maxResults": 1})
        payload = _request(Request(
            f"{GEOCODE_URL}?{parameters}",
            headers={
                "TomTom-Api-Key": self.api_key,
                "TomTom-Api-Version": "2",
                "Attributes": "results(title,position,accessPoints)",
            },
        ))
        try:
            matches = _records(payload["results"])
            if not matches:
                return None

            match = matches[0]
            access_points = _records(match.get("accessPoints") or [])
            location = next(
                (point["position"] for point in access_points if point.get("preferredRouting")),
                match["position"],
            )
            longitude, latitude = _coordinates(*location["coordinates"])
            label = match["title"]
            if not isinstance(label, str) or not label:
                raise ValueError("TomTom returned an empty place label")
        except (KeyError, TypeError, ValueError):
            raise TomTomServiceError("TomTom returned an invalid place") from None

        return {"label": label, "latitude": latitude, "longitude": longitude}

    def truck_routes(
        self, origin, destination, departure_time: datetime, *, checkpoint_interval_miles=None
    ):
        start = f"{origin['latitude']:.7f},{origin['longitude']:.7f}"
        end = f"{destination['latitude']:.7f},{destination['longitude']:.7f}"
        parameters = {
            "key": self.api_key,
            "departAt": departure_time.isoformat(),
            "travelMode": "truck",
            "vehicleCommercial": "true",
            "maxAlternatives": 2,
            "routeRepresentation": "polyline",
            "sectionType": "travelMode",
        }
        if checkpoint_interval_miles is not None:
            parameters["extendedRouteRepresentation"] = ["distance", "travelTime"]
        query = urlencode(parameters, doseq=True)
        payload = _request(Request(
            f"{ROUTES_URL}/{start}:{end}/json?{query}",
            headers={"Accept-Encoding": "gzip"},
        ))
        routes = []
        seen_shapes = set()
        try:
            for route in _records(payload["routes"]):
                sections = _records(route.get("sections", []))
                if any(section.get("travelMode") == "other" for section in sections):
                    continue
                candidate = _route_summary(route, departure_time, checkpoint_interval_miles)
                shape = candidate["geometry"]["coordinates"]
                if shape in seen_shapes:
                    continue
                seen_shapes.add(shape)
                routes.append({"id": f"route-{len(routes) + 1}", **candidate})
                if len(routes) == 3:
                    break
        except (KeyError, TypeError, ValueError, OverflowError):
            raise TomTomServiceError("TomTom returned invalid routes") from None

        return routes
