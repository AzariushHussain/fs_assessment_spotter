from datetime import UTC, datetime

from django.conf import settings
from django.http import JsonResponse
from django.views.decorators.http import require_GET, require_safe

from .checkpoints import CHECKPOINT_INTERVALS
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

    return JsonResponse({
        "origin": origin,
        "destination": destination,
        "checkpoint_interval_miles": checkpoint_interval_miles,
        "routes": routes,
    })
