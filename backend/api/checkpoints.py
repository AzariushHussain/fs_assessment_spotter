from bisect import bisect_left
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import accumulate, count, pairwise
from math import asin, cos, isclose, radians, sin, sqrt


METERS_PER_MILE = 1609.344
EARTH_RADIUS_METERS = 6_371_008.8
CHECKPOINT_INTERVALS = (10, 25, 50)


@dataclass(frozen=True)
class RouteProgress:
    point_index: int
    distance_meters: float
    elapsed_seconds: float


def _shape_distance(start, end):
    start_lat, end_lat = radians(start[1]), radians(end[1])
    longitude_delta = radians(end[0] - start[0])
    haversine = (
        sin((end_lat - start_lat) / 2) ** 2
        + cos(start_lat) * cos(end_lat) * sin(longitude_delta / 2) ** 2
    )
    return 2 * EARTH_RADIUS_METERS * asin(sqrt(min(1, haversine)))


def _interpolate_position(coordinates, shape_distances, start_index, end_index, fraction):
    start_distance = shape_distances[start_index]
    end_distance = shape_distances[end_index]
    if fraction == 1:
        return coordinates[end_index]
    if start_distance == end_distance:
        return coordinates[start_index]

    target_distance = start_distance + fraction * (end_distance - start_distance)
    right = bisect_left(shape_distances, target_distance, start_index + 1, end_index + 1)
    left = right - 1
    edge_length = shape_distances[right] - shape_distances[left]
    if edge_length == 0:
        return coordinates[left]

    edge_fraction = (target_distance - shape_distances[left]) / edge_length
    start_lon, start_lat = coordinates[left]
    end_lon, end_lat = coordinates[right]
    # Follow the shorter longitude change when the shape crosses the date line.
    longitude_delta = (end_lon - start_lon + 180) % 360 - 180
    longitude = (start_lon + edge_fraction * longitude_delta + 180) % 360 - 180
    latitude = start_lat + edge_fraction * (end_lat - start_lat)
    return longitude, latitude


def _checkpoint(mile, coordinate, departure_time, elapsed_seconds):
    longitude, latitude = coordinate
    return {
        "mile": mile,
        "longitude": longitude,
        "latitude": latitude,
        "eta": (departure_time + timedelta(seconds=elapsed_seconds)).isoformat(
            timespec="seconds"
        ),
    }


def sample_checkpoints(
    coordinates: Sequence[tuple[float, float]],
    *,
    route_meters: float,
    duration_seconds: float,
    departure_time: datetime,
    interval_miles: int,
    progress: Sequence[RouteProgress] = (),
) -> list[dict]:
    """Sample a route using its distance and elapsed-time progress when available."""
    if interval_miles not in CHECKPOINT_INTERVALS:
        raise ValueError("Checkpoint intervals must be 10, 25, or 50 miles")

    anchors = progress or (
        RouteProgress(0, 0, 0),
        RouteProgress(len(coordinates) - 1, route_meters, duration_seconds),
    )
    road_distances = [anchor.distance_meters for anchor in anchors]
    shape_distances = list(accumulate(
        (_shape_distance(start, end) for start, end in pairwise(coordinates)),
        initial=0.0,
    ))

    checkpoints = [_checkpoint(0, coordinates[0], departure_time, 0)]
    for mile in count(interval_miles, interval_miles):
        target_meters = mile * METERS_PER_MILE
        if target_meters >= route_meters or isclose(
            target_meters, route_meters, rel_tol=0, abs_tol=1e-6
        ):
            break

        right = bisect_left(road_distances, target_meters, lo=1)
        start, end = anchors[right - 1], anchors[right]
        fraction = (target_meters - start.distance_meters) / (
            end.distance_meters - start.distance_meters
        )
        coordinate = _interpolate_position(
            coordinates, shape_distances, start.point_index, end.point_index, fraction
        )
        elapsed_seconds = start.elapsed_seconds + fraction * (
            end.elapsed_seconds - start.elapsed_seconds
        )
        checkpoints.append(_checkpoint(mile, coordinate, departure_time, elapsed_seconds))

    checkpoints.append(_checkpoint(
        route_meters / METERS_PER_MILE, coordinates[-1], departure_time, duration_seconds
    ))
    return checkpoints
