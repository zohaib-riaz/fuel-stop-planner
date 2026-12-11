from django.urls import include, path

from planner import views

handler404 = "planner.views.not_found"

urlpatterns = [
    path("health/", views.health),
    path("api/v1/", include("planner.urls")),
    path("plans/<str:plan_id>/map/", views.plan_map, name="plan-map"),
]
