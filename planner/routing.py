from dataclasses import dataclass

import numpy as np
import requests
from django.conf import settings

METERS_PER_MILE = 1609.344


class NoRouteError(Exception):
    pass


class RoutingUnavailable(Exception):
    pass


@dataclass(frozen=True)
class Route:
    points: np.ndarray  # (N, 2) lat, lng
    distance_miles: float
    duration_hours: float


def fetch_route(origin, destination):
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
        body = {}
    if body.get("code") in ("NoRoute", "NoSegment"):
        raise NoRouteError("No drivable route between these locations.")
    routes = body.get("routes") or []
    if r.status_code != 200 or not routes:
        raise RoutingUnavailable(f"The routing service failed (HTTP {r.status_code}).")

    route = routes[0]
    lnglat = np.asarray(route["geometry"]["coordinates"], dtype=float)
    return Route(
        points=lnglat[:, ::-1].copy(),
        distance_miles=route["distance"] / METERS_PER_MILE,
        duration_hours=route["duration"] / 3600,
    )
