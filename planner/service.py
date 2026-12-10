import hashlib
import time
from decimal import ROUND_HALF_UP, Decimal

import numpy as np
from django.conf import settings

from fueldata.models import current_version, load_station_arrays
from fueldata.places import COORDS, parse_location
from planner.corridor import stations_along
from planner.errors import SameLocation
from planner.geo import haversine, simplify
from planner.models import TripPlan
from planner.optimizer import InfeasibleRoute, Node, optimize
from planner.routing import fetch_route

START_WINDOW_MILES = 15
START_MAX_DISTANCE_MILES = 75


def money(value):
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def display_name(raw, point):
    if isinstance(raw, str) and not COORDS.match(raw.strip()):
        return " ".join(raw.split())[:200]
    return f"{point[0]:g},{point[1]:g}"


def plan_total(plan):
    return sum((money(p.cost) for p in plan.purchases), Decimal("0.00"))


def plan_key(origin, destination, stop_penalty):
    raw = "|".join(
        [
            f"{origin[0]:.4f},{origin[1]:.4f}",
            f"{destination[0]:.4f},{destination[1]:.4f}",
            f"{stop_penalty:g}",
            current_version(),
            f"{settings.CORRIDOR_MILES:g}",
            f"{settings.FUEL_TANK_MILES}",
            f"{settings.FUEL_MPG:g}",
        ]
    )
    return hashlib.sha1(raw.encode()).hexdigest()


def get_plan(plan_id):
    return TripPlan.objects.filter(id=plan_id).values_list("body", flat=True).first()


def build_plan(origin, destination, stop_penalty):
    started = time.perf_counter()
    start_at, end_at = parse_location(origin), parse_location(destination)
    if np.allclose(start_at, end_at, atol=1e-3):
        raise SameLocation("Origin and destination are the same place.")

    key = plan_key(start_at, end_at, stop_penalty)
    if (body := get_plan(key)) is not None:
        return {**body, "meta": _meta(started, cached=True)}

    route = fetch_route(start_at, end_at)
    routed = time.perf_counter()
    stations = load_station_arrays()
    candidates = stations_along(route, stations, settings.CORRIDOR_MILES)
    start = _start_node(start_at, candidates, stations)
    mpg = settings.FUEL_MPG

    def nodes(penalty, detours=True):
        out = [start]
        for c in candidates:
            price = stations.prices[c.index]
            detour = 2 * c.offset_miles / mpg * price if detours else 0.0
            out.append(Node(c.mile, price, penalty + detour, c))
        return out

    tank = settings.FUEL_TANK_MILES
    plan = optimize(nodes(stop_penalty), route.distance_miles, tank, mpg)
    cheapest = optimize(nodes(0.0, detours=False), route.distance_miles, tank, mpg)

    body = {
        "plan_id": key,
        "origin": display_name(origin, start_at),
        "destination": display_name(destination, end_at),
        "route": {
            "distance_miles": round(route.distance_miles, 1),
            "duration_hours": round(route.duration_hours, 2),
            "geometry": {
                "type": "LineString",
                "coordinates": [
                    [round(lng, 5), round(lat, 5)]
                    for lat, lng in simplify(route.points, 0.1).tolist()
                ],
            },
        },
        **_fuel_section(plan, stations, start_at, stop_penalty),
    }
    body["summary"]["cheapest_possible_cost"] = str(plan_total(cheapest))
    TripPlan.objects.update_or_create(
        id=key,
        defaults={
            "origin": body["origin"],
            "destination": body["destination"],
            "stop_penalty": stop_penalty,
            "body": body,
        },
    )
    meta = _meta(started, cached=False)
    meta["timings_ms"] = {
        "routing": round((routed - started) * 1000, 1),
        "planning": round((time.perf_counter() - routed) * 1000, 1),
    }
    return {**body, "meta": meta}


def _meta(started, cached):
    return {
        "routing_calls": 0 if cached else 1,
        "cached": cached,
        "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
    }


def _start_node(origin, candidates, stations):
    """The trip starts with an empty tank; fuel bought at the start is priced at a
    nearby station: the cheapest one on the first stretch of the route, or failing
    that the closest one."""
    early = [c for c in candidates if c.mile <= START_WINDOW_MILES]
    if early:
        idx = min(early, key=lambda c: stations.prices[c.index]).index
        distance = next(c.offset_miles for c in early if c.index == idx)
    else:
        if len(stations.prices) == 0:
            raise InfeasibleRoute(0, 0, "No fuel stations are loaded.")
        dists = haversine(origin[0], origin[1], stations.lat, stations.lng)
        idx = int(np.argmin(dists))
        distance = float(dists[idx])
        if distance > START_MAX_DISTANCE_MILES:
            raise InfeasibleRoute(
                0,
                0,
                f"No fuel prices within {START_MAX_DISTANCE_MILES} miles of the start "
                f"(nearest station is {distance:.0f} miles away).",
            )
    return Node(0.0, float(stations.prices[idx]), 0.0, {"start": idx, "distance": distance})


def _fuel_section(plan, stations, origin, stop_penalty):
    stops = []
    for p in plan.purchases:
        gallons, cost = round(p.gallons, 2), money(p.cost)
        if isinstance(p.node.ref, dict):
            idx = p.node.ref["start"]
            stops.append(
                {
                    "type": "start",
                    "route_mile": 0,
                    "location": {"lat": origin[0], "lng": origin[1]},
                    "price_per_gallon": f"{p.node.price:.3f}",
                    "gallons": gallons,
                    "cost": str(cost),
                    "priced_from": {
                        **_station(stations, idx),
                        "distance_miles": round(p.node.ref["distance"], 1),
                    },
                }
            )
        else:
            c = p.node.ref
            stops.append(
                {
                    "type": "station",
                    **_station(stations, c.index),
                    "route_mile": round(c.mile, 1),
                    "detour_miles": round(c.offset_miles, 1),
                    "price_per_gallon": f"{p.node.price:.3f}",
                    "gallons": gallons,
                    "cost": str(cost),
                }
            )
    return {
        "fuel_stops": stops,
        "summary": {
            "total_gallons": round(sum(s["gallons"] for s in stops), 2),
            "total_cost": str(sum((Decimal(s["cost"]) for s in stops), Decimal("0.00"))),
            "stop_count": sum(s["type"] == "station" for s in stops),
            "stop_penalty": stop_penalty,
            "mpg": settings.FUEL_MPG,
            "tank_range_miles": settings.FUEL_TANK_MILES,
        },
    }


def _station(stations, idx):
    return {
        "opis_id": int(stations.ids[idx]),
        "name": stations.names[idx],
        "city": stations.cities[idx],
        "state": stations.states[idx],
        "location": {"lat": float(stations.lat[idx]), "lng": float(stations.lng[idx])},
    }
