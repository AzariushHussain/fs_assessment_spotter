import json
from datetime import datetime
from http.client import HTTPException
from math import isfinite
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


GEOCODE_URL = "https://api.tomtom.com/maps/orbis/places/geocode"
ROUTES_URL = "https://api.tomtom.com/routing/1/calculateRoute"
METERS_PER_MILE = 1609.344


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


def _route_summary(route):
    distance = route["summary"]["lengthInMeters"]
    duration = route["summary"]["travelTimeInSeconds"]
    if not all(isfinite(value) and value > 0 for value in (distance, duration)):
        raise ValueError("TomTom returned an invalid route summary")

    coordinates = []
    for leg in _records(route["legs"]):
        for point in _records(leg["points"]):
            coordinate = _coordinates(point["longitude"], point["latitude"])
            if not coordinates or coordinates[-1] != coordinate:
                coordinates.append(coordinate)

    if len(coordinates) < 2:
        raise ValueError("TomTom returned an incomplete route shape")

    return {
        "distance_miles": distance / METERS_PER_MILE,
        "duration_minutes": duration / 60,
        "geometry": {"type": "LineString", "coordinates": tuple(coordinates)},
    }


def _error_code(response):
    try:
        return json.load(response)["detailedError"]["code"]
    except (OSError, HTTPException, KeyError, TypeError, ValueError):
        return None


def _request(request):
    try:
        with urlopen(request, timeout=8) as response:
            payload = json.load(response)
    except HTTPError as error:
        with error:
            if error.code in (401, 403):
                raise TomTomAccessError("TomTom denied access") from None
            if error.code in (400, 404) and _error_code(error) in (
                "NO_ROUTE_FOUND", "MAP_MATCHING_FAILURE"
            ):
                return {"routes": []}
        raise TomTomServiceError("TomTom request failed") from None
    except (OSError, HTTPException, ValueError):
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

    def truck_routes(self, origin, destination, departure_time: datetime):
        start = f"{origin['latitude']:.7f},{origin['longitude']:.7f}"
        end = f"{destination['latitude']:.7f},{destination['longitude']:.7f}"
        parameters = urlencode({
            "key": self.api_key,
            "departAt": departure_time.isoformat(),
            "travelMode": "truck",
            "vehicleCommercial": "true",
            "maxAlternatives": 2,
            "routeRepresentation": "polyline",
            "sectionType": "travelMode",
        })
        payload = _request(f"{ROUTES_URL}/{start}:{end}/json?{parameters}")
        routes = []
        seen_shapes = set()
        try:
            for route in _records(payload["routes"]):
                sections = _records(route.get("sections", []))
                if any(section.get("travelMode") == "other" for section in sections):
                    continue
                candidate = _route_summary(route)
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
