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
    located = Station.objects.filter(lat__isnull=False).count()
    return JsonResponse({"status": "ok", "stations": located})


def with_map_url(request, body):
    route = {
        **body["route"],
        "map_url": request.build_absolute_uri(reverse("plan-map", args=[body["plan_id"]])),
    }
    return {**body, "route": route}


class PlanRateThrottle(AnonRateThrottle):
    scope = "plans"

    def get_rate(self):
        return settings.PLAN_RATE_LIMIT


class PlanView(APIView):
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
    def get(self, request, plan_id):
        started = time.perf_counter()
        body = get_plan(plan_id)
        if body is None:
            raise NotFound("No plan with that id.")
        elapsed = round((time.perf_counter() - started) * 1000, 1)
        meta = {"routing_calls": 0, "cached": True, "elapsed_ms": elapsed}
        return Response(with_map_url(request, {**body, "meta": meta}))


def not_found(request, exception=None):
    return JsonResponse(
        error_body("not_found", "No such endpoint. Plans are under /api/v1/plans/."), status=404
    )


def plan_map(request, plan_id):
    body = get_plan(plan_id)
    if body is None:
        return render(request, "planner/map.html", {"title": "Plan not found"}, status=404)
    title = f"{body['origin']} to {body['destination']}"
    return render(request, "planner/map.html", {"plan": body, "title": title})
