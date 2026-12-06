from django.urls import path

from .views import health, route_options, route_weather


urlpatterns = [
    path("health/", health, name="health"),
    path("routes/", route_options, name="route-options"),
    path("routes/weather/", route_weather, name="route-weather"),
]
