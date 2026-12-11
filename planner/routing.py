"""Gets the driving route from OSRM. This is the only call the app makes to the outside."""

import hashlib
import zlib
from dataclasses import dataclass

import numpy as np
import requests
from django.conf import settings

METERS_PER_MILE = 1609.344


class NoRouteError(Exception):
    """OSRM found no drivable route."""


class RoutingUnavailable(Exception):
    """OSRM timed out, failed or sent something we can't read."""


@dataclass(frozen=True)
class Route:
    """Distance, duration and the route's points as (lat, lng)."""

    points: np.ndarray  # (N, 2) lat, lng
    distance_miles: float
    duration_hours: float


def fetch_route(origin, destination):
    """Ask OSRM for the route between two points."""
    coords = f"{origin[1]},{origin[0]};{destination[1]},{destination[0]}"
    url = f"{settings.OSRM_URL.rstrip('/')}/route/v1/driving/{coords}"
    try:
        r = requests.get(
            url,
            params={"overview": "full", "geometries": "geojson"},
            timeout=settings.OSRM_TIMEOUT,
        )
    except requests.RequestException as e:
        raise RoutingUnavailable("The routing service did not respond.") from e

    try:
        body = r.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise RoutingUnavailable(f"The routing service failed (HTTP {r.status_code}).")
    if body.get("code") in ("NoRoute", "NoSegment"):
        raise NoRouteError("No drivable route between these locations.")
    if r.status_code != 200:
        raise RoutingUnavailable(f"The routing service failed (HTTP {r.status_code}).")

    try:
        route = body["routes"][0]
        lnglat = np.asarray(route["geometry"]["coordinates"], dtype=float)
        distance, duration = float(route["distance"]), float(route["duration"])
    except (KeyError, IndexError, TypeError, ValueError) as e:
        raise RoutingUnavailable("The routing service returned an unexpected response.") from e
    if lnglat.ndim != 2 or lnglat.shape[0] < 2 or lnglat.shape[1] != 2:
        raise RoutingUnavailable("The routing service returned an empty route.")
    return Route(
        points=lnglat[:, ::-1].copy(),
        distance_miles=distance / METERS_PER_MILE,
        duration_hours=duration / 3600,
    )


def route_between(origin, destination):
    """The stored route for this pair if there is one, else one OSRM call.

    Returns (route, called). Only successful routes are stored.
    """
    from planner.models import StoredRoute

    ends = f"{origin[0]:.4f},{origin[1]:.4f}|{destination[0]:.4f},{destination[1]:.4f}"
    key = hashlib.sha1(f"{ends}|{settings.OSRM_URL}".encode()).hexdigest()
    if (row := StoredRoute.objects.filter(id=key).first()) is not None:
        points = np.frombuffer(zlib.decompress(bytes(row.points)), dtype=float).reshape(-1, 2)
        return Route(points, row.distance_miles, row.duration_hours), False
    route = fetch_route(origin, destination)
    StoredRoute.objects.update_or_create(
        id=key,
        defaults={
            "distance_miles": route.distance_miles,
            "duration_hours": route.duration_hours,
            "points": zlib.compress(route.points.astype(float).tobytes()),
        },
    )
    return route, True
