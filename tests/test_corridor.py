import json
import time
from pathlib import Path

import numpy as np
import pytest
from django.core.management import call_command

from fueldata.models import StationArrays, load_station_arrays
from planner.corridor import stations_along
from planner.geo import haversine
from planner.routing import Route

FIXTURE = Path(__file__).parent / "fixtures" / "osrm_chicago_houston.json"


def arrays(lat, lng, prices):
    n = len(lat)
    return StationArrays(
        ids=np.arange(n),
        names=["s"] * n,
        cities=["c"] * n,
        states=["TX"] * n,
        prices=np.array(prices, dtype=float),
        lat=np.array(lat, dtype=float),
        lng=np.array(lng, dtype=float),
    )


def straight_route():
    pts = np.column_stack([np.full(300, 35.0), np.linspace(-100, -95, 300)])
    return Route(points=pts, distance_miles=float(haversine(35, -100, 35, -95)), duration_hours=5)


def test_only_stations_inside_corridor():
    lat_3mi, lat_20mi = 35 + 3 / 69.1, 35 + 20 / 69.1
    st = arrays([lat_3mi, lat_20mi], [-98.0, -97.0], [3.0, 2.0])
    found = stations_along(straight_route(), st, corridor_miles=10)
    assert [c.index for c in found] == [0]
    assert found[0].offset_miles == pytest.approx(3, abs=0.6)
    assert found[0].mile == pytest.approx(haversine(35, -100, 35, -98), abs=1)


def test_sorted_and_scaled_to_road_distance():
    st = arrays([35.0, 35.0], [-96.0, -99.0], [3.0, 3.0])
    route = straight_route()
    road = Route(route.points, route.distance_miles * 1.2, route.duration_hours)
    found = stations_along(road, st, corridor_miles=5)
    assert [c.index for c in found] == [1, 0]
    assert found[1].mile == pytest.approx(haversine(35, -100, 35, -96) * 1.2, abs=1.5)


@pytest.mark.django_db
def test_real_route_and_stations():
    call_command("import_fuel_prices", verbosity=0)
    body = json.loads(FIXTURE.read_text())["routes"][0]
    pts = np.array(body["geometry"]["coordinates"])[:, ::-1]
    route = Route(pts, body["distance"] / 1609.344, body["duration"] / 3600)
    st = load_station_arrays()
    start = time.perf_counter()
    found = stations_along(route, st, corridor_miles=10)
    elapsed = time.perf_counter() - start
    miles = [c.mile for c in found]
    assert len(found) > 100
    assert max(np.diff([0, *miles, route.distance_miles])) < 150
    assert elapsed < 0.25
