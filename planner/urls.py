from django.urls import path

from planner import views

urlpatterns = [
    path("plans/", views.PlanView.as_view(), name="plans"),
    path("plans/<str:plan_id>/", views.PlanDetailView.as_view(), name="plan-detail"),
]
