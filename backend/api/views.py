from datetime import UTC, datetime
from math import isfinite

from django.conf import settings
from django.http import JsonResponse
from django.views.decorators.http import require_GET, require_safe

from .checkpoints import CHECKPOINT_INTERVALS
from .route_weather import score_route_options
from .tomtom import TomTomClient, TomTomServiceError


@require_safe
def health(request):
    return JsonResponse({"status": "ok"})


@require_GET
def route_options(request):
    origin_query = request.GET.get("origin", "").strip()
    destination_query = request.GET.get("destination", "").strip()
    if not all(1 <= len(query) <= 256 for query in (origin_query, destination_query)):
        return JsonResponse(
            {"error": "Enter an origin and destination of up to 256 characters each."},
            status=400,
        )

    try:
        departure = datetime.fromisoformat(request.GET.get("departure_time", ""))
        if departure.utcoffset() is None:
            raise ValueError("Departure time needs a timezone")
        departure = departure.astimezone(UTC)
    except (ValueError, OverflowError):
        return JsonResponse(
            {"error": "Enter a departure_time with a timezone offset."}, status=400
        )

    try:
        checkpoint_interval_miles = int(request.GET.get("checkpoint_interval_miles", "25"))
        if checkpoint_interval_miles not in CHECKPOINT_INTERVALS:
            raise ValueError("Invalid checkpoint interval")
    except ValueError:
        return JsonResponse(
            {"error": "checkpoint_interval_miles must be 10, 25, or 50."}, status=400
        )

    requested_load = request.GET.get("load_lb")
    try:
        load_lb = float(requested_load) if requested_load is not None else None
        if load_lb is not None and (not isfinite(load_lb) or load_lb < 0):
            raise ValueError("Invalid load weight")
    except ValueError:
        return JsonResponse(
            {"error": "load_lb must be a finite, nonnegative weight in pounds."}, status=400
        )

    forecast_requested = request.GET.get("include_forecast", "0")
    if forecast_requested not in ("0", "1") or (forecast_requested == "1" and load_lb is None):
        return JsonResponse(
            {"error": "Use include_forecast=1 with load_lb to request the forecast heatmap."},
            status=400,
        )

    if not settings.TOMTOM_API_KEY:
        return JsonResponse({"error": "Truck routing is currently unavailable."}, status=503)

    tomtom = TomTomClient(settings.TOMTOM_API_KEY)
    try:
        origin = tomtom.geocode(origin_query)
        if origin is None:
            return JsonResponse({"error": "Origin could not be located."}, status=404)
        destination = tomtom.geocode(destination_query)
        if destination is None:
            return JsonResponse({"error": "Destination could not be located."}, status=404)
        routes = tomtom.truck_routes(
            origin, destination, departure, checkpoint_interval_miles=checkpoint_interval_miles
        )
    except TomTomServiceError:
        return JsonResponse({"error": "TomTom could not provide routes right now."}, status=502)

    data = {
        "origin": origin,
        "destination": destination,
        "checkpoint_interval_miles": checkpoint_interval_miles,
        "routes": routes,
    }
    if load_lb is not None:
        data.update(score_route_options(
            routes, load_lb=load_lb, include_forecast=forecast_requested == "1"
        ))

    return JsonResponse(data)
