from django.urls import path

from .views import health, route_options


urlpatterns = [
    path("health/", health, name="health"),
    path("routes/", route_options, name="route-options"),
]
