"""HTTP endpoints: plan a trip, fetch a saved plan, the map page and the health check."""

import time

from django.conf import settings
from django.http import JsonResponse
from django.shortcuts import render
from django.urls import reverse
from rest_framework.exceptions import NotFound
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework.views import APIView

from fueldata.models import Station
from planner.errors import error_body
from planner.serializers import PlanRequestSerializer
from planner.service import build_plan, get_plan


def health(request):
    """Quick check that the app is up and stations are loaded."""
    located = Station.objects.filter(lat__isnull=False).count()
    return JsonResponse({"status": "ok", "stations": located})


def with_map_url(request, body):
    """Adds the full link to the plan's map page."""
    route = {
        **body["route"],
        "map_url": request.build_absolute_uri(reverse("plan-map", args=[body["plan_id"]])),
    }
    return {**body, "route": route}


class PlanRateThrottle(AnonRateThrottle):
    """Limits plan requests per client, so the free routing service isn't flooded."""

    scope = "plans"

    def get_rate(self):
        return settings.PLAN_RATE_LIMIT


class PlanView(APIView):
    """Plan a trip, by POST body or GET query string."""

    throttle_classes = [PlanRateThrottle]

    def get(self, request):
        return self._plan(request, request.query_params.dict())

    def post(self, request):
        return self._plan(request, request.data)

    def _plan(self, request, data):
        s = PlanRequestSerializer(data=data)
        s.is_valid(raise_exception=True)
        body = build_plan(**s.validated_data)
        return Response(with_map_url(request, body))


class PlanDetailView(APIView):
    """Return a saved plan by its id."""

    def get(self, request, plan_id):
        started = time.perf_counter()
        body = get_plan(plan_id)
        if body is None:
            raise NotFound("No plan with that id.")
        elapsed = round((time.perf_counter() - started) * 1000, 1)
        meta = {"routing_calls": 0, "cached": True, "elapsed_ms": elapsed}
        return Response(with_map_url(request, {**body, "meta": meta}))


def not_found(request, exception=None):
    """Unknown URLs get the same JSON error shape as the API."""
    return JsonResponse(
        error_body("not_found", "No such endpoint. Plans are under /api/v1/plans/."), status=404
    )


def plan_map(request, plan_id):
    """Map page for a saved plan."""
    body = get_plan(plan_id)
    if body is None:
        return render(request, "planner/map.html", {"title": "Plan not found"}, status=404)
    title = f"{body['origin']} to {body['destination']}"
    return render(request, "planner/map.html", {"plan": body, "title": title})
