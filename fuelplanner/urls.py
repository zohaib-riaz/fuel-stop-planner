from django.urls import include, path

from planner import views

urlpatterns = [
    path("health/", views.health),
    path("api/v1/", include("planner.urls")),
    path("plans/<str:plan_id>/map/", views.plan_map, name="plan-map"),
]
