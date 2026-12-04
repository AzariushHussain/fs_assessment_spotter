from datetime import UTC, datetime, timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from ...tomtom import TomTomAccessError, TomTomClient, TomTomServiceError


class Command(BaseCommand):
    help = "Verify the configured TomTom key with a sample truck trip."

    def handle(self, *args, **options):
        if not settings.TOMTOM_API_KEY:
            raise CommandError("Set TOMTOM_API_KEY in the project .env file or environment.")

        tomtom = TomTomClient(settings.TOMTOM_API_KEY)
        service = "Geocoding"
        try:
            origin = tomtom.geocode("Portland, OR, USA")
            destination = tomtom.geocode("Seattle, WA, USA")
            if origin is None or destination is None:
                raise CommandError("TomTom Geocoding could not locate the sample trip.")

            service = "Routing"
            departure = datetime.now(UTC) + timedelta(hours=1)
            routes = tomtom.truck_routes(origin, destination, departure)
        except TomTomAccessError:
            raise CommandError(
                f"TomTom {service} denied access. Check the API key and its permissions."
            ) from None
        except TomTomServiceError:
            raise CommandError(f"Could not verify TomTom {service}. Try again shortly.") from None

        if not routes:
            raise CommandError("TomTom Routing returned no usable truck route for the sample trip.")

        self.stdout.write(self.style.SUCCESS(
            "TomTom accepted the API key for geocoding and truck routing."
        ))
