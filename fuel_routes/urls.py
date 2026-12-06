from django.urls import path

from . import views

app_name = "fuel_routes"

urlpatterns = [
    path("route/", views.RoutePlanView.as_view(), name="route-plan"),
    path("route/map/", views.route_map_view, name="route-map"),
    path("health/", views.health_view, name="health"),
    # Same endpoints without the trailing slash: Django cannot redirect a POST to add it,
    # and some clients drop it.
    path("route", views.RoutePlanView.as_view()),
    path("route/map", views.route_map_view),
    path("health", views.health_view),
]
