"""Builds a trip plan: route, stations near it, the cheapest fuel stops, and the totals."""

import hashlib
import time
from decimal import ROUND_HALF_UP, Decimal

import numpy as np
from django.conf import settings

from fueldata.models import current_version, load_station_arrays
from fueldata.places import COORDS, parse_location
from planner.corridor import stations_along
from planner.errors import NoStationData, SameLocation
from planner.geo import haversine, simplify
from planner.models import TripPlan
from planner.optimizer import InfeasibleRoute, Node, optimize
from planner.routing import route_between

PLAN_FORMAT = "5"
START_WINDOW_MILES = 15
START_MAX_DISTANCE_MILES = 75


def money(value):
    """Round to cents."""
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def display_name(raw, point):
    """How a place is shown back in the response."""
    if isinstance(raw, str) and not COORDS.match(raw.strip()):
        return " ".join(raw.split())[:200]
    return ",".join(f"{v:.5f}".rstrip("0").rstrip(".") for v in point)


def plan_total(plan):
    """Total cost, as the sum of the rounded stop costs."""
    return sum((money(p.cost) for p in plan.purchases), Decimal("0.00"))


def floor_total(plan, cheapest):
    """The lowest the fuel alone could cost, never shown above the plan itself."""
    # Both are rounded per stop, so the floor can land a cent above a plan that is just as cheap.
    return min(plan_total(cheapest), plan_total(plan))


def plan_key(origin, destination, stop_penalty, version):
    """Plan id: same trip, settings and price file give the same id."""
    raw = "|".join(
        [
            f"{origin[0]:.4f},{origin[1]:.4f}",
            f"{destination[0]:.4f},{destination[1]:.4f}",
            repr(float(stop_penalty)),
            version,
            PLAN_FORMAT,
            f"{settings.CORRIDOR_MILES:g}",
            f"{settings.FUEL_TANK_MILES}",
            f"{settings.FUEL_MPG:g}",
        ]
    )
    return hashlib.sha1(raw.encode()).hexdigest()


def get_plan(plan_id):
    """A saved plan, or None."""
    return TripPlan.objects.filter(id=plan_id).values_list("body", flat=True).first()


def build_plan(origin, destination, stop_penalty):
    """Plan a trip from start to finish, or return the saved plan if it exists."""
    started = time.perf_counter()
    start_at, end_at = parse_location(origin), parse_location(destination)
    if np.allclose(start_at, end_at, atol=1e-3):
        raise SameLocation("Origin and destination are the same place.")

    names = {
        "origin": display_name(origin, start_at),
        "destination": display_name(destination, end_at),
    }
    version = current_version()
    key = plan_key(start_at, end_at, stop_penalty, version)
    if (body := get_plan(key)) is not None:
        return {**body, **names, "meta": _meta(started, cached=True)}

    stations = load_station_arrays(version)
    _, nearest = _nearest_station(start_at, stations)
    if nearest > settings.FUEL_TANK_MILES:
        raise InfeasibleRoute(
            0,
            0,
            f"No fuel prices within {settings.FUEL_TANK_MILES} miles of the start "
            f"(nearest station is {nearest:.0f} miles away).",
        )
    routing_started = time.perf_counter()
    route, called = route_between(start_at, end_at)
    routed = time.perf_counter()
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
        **names,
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
    body["summary"]["cheapest_possible_cost"] = str(floor_total(plan, cheapest))
    TripPlan.objects.update_or_create(
        id=key,
        defaults={
            "origin": body["origin"],
            "destination": body["destination"],
            "stop_penalty": stop_penalty,
            "body": body,
        },
    )
    meta = _meta(started, cached=False, routing_calls=int(called))
    meta["timings_ms"] = {
        "routing": round((routed - routing_started) * 1000, 1),
        "planning": round((time.perf_counter() - routed) * 1000, 1),
    }
    return {**body, "meta": meta}


def _meta(started, cached, routing_calls=0):
    """Timing and routing-call info for the response."""
    return {
        "routing_calls": routing_calls,
        "cached": cached,
        "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
    }


def _nearest_station(origin, stations):
    """Closest station to a point, and how far it is."""
    if len(stations.prices) == 0:
        raise NoStationData("No fuel prices are loaded on the server.")
    dists = haversine(origin[0], origin[1], stations.lat, stations.lng)
    idx = int(np.argmin(dists))
    return idx, float(dists[idx])


def _start_node(origin, candidates, stations):
    """Fuel for the first leg is bought at the start. Its price comes from the cheapest
    station in the first few miles of the route, else from the closest station; past 75
    miles that price is only an estimate and is flagged as one."""
    early = [c.index for c in candidates if c.mile <= START_WINDOW_MILES]
    if early:
        idx = min(early, key=lambda i: stations.prices[i])
        distance = float(haversine(origin[0], origin[1], stations.lat[idx], stations.lng[idx]))
    else:
        idx, distance = _nearest_station(origin, stations)
    ref = {"start": idx, "distance": distance, "estimated": distance > START_MAX_DISTANCE_MILES}
    return Node(0.0, float(stations.prices[idx]), 0.0, ref)


def _fuel_section(plan, stations, origin, stop_penalty):
    """The fuel_stops list and the summary for the response."""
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
                        "estimated": p.node.ref["estimated"],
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
            "total_gallons": round(plan.total_gallons, 2),
            "total_cost": str(sum((Decimal(s["cost"]) for s in stops), Decimal("0.00"))),
            "stop_count": sum(s["type"] == "station" for s in stops),
            "stop_penalty": stop_penalty,
            "mpg": settings.FUEL_MPG,
            "tank_range_miles": settings.FUEL_TANK_MILES,
        },
    }


def _station(stations, idx):
    """Name, city and location of one station."""
    return {
        "opis_id": int(stations.ids[idx]),
        "name": stations.names[idx],
        "city": stations.cities[idx],
        "state": stations.states[idx],
        "location": {"lat": float(stations.lat[idx]), "lng": float(stations.lng[idx])},
    }
