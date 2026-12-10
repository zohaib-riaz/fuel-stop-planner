"""One test per line of the assignment brief, run through the public API."""

import csv
from collections import defaultdict
from decimal import Decimal

import pytest
from django.conf import settings

URL = "/api/v1/plans/"
TRIP = {"origin": "Chicago, IL", "destination": "Houston, TX"}
TANK, MPG = 500, 10


def post(client, body):
    return client.post(URL, body, content_type="application/json")


def plan(client, **extra):
    r = post(client, {**TRIP, **extra})
    assert r.status_code == 200, r.content
    return r.json()


@pytest.fixture(scope="module")
def csv_prices():
    prices = defaultdict(list)
    with open(settings.DATA_DIR / "fuel-prices-for-be-assessment.csv", newline="") as f:
        for row in csv.DictReader(f):
            prices[int(row["OPIS Truckstop ID"])].append(Decimal(row["Retail Price"]))
    return prices


def fill_points(body):
    for stop in body["fuel_stops"]:
        yield stop["route_mile"], stop["gallons"]


@pytest.mark.parametrize(
    "origin",
    ["Chicago, IL", "chicago, illinois", "41.84,-87.68", {"lat": 41.84, "lng": -87.68}],
)
def test_start_can_be_city_state_or_coordinates(client, stations, osrm, origin):
    r = post(client, {"origin": origin, "destination": "Houston, TX"})
    assert r.status_code == 200, r.content


@pytest.mark.parametrize(
    "origin",
    ["Toronto, ON", "43.65,-79.38", "32.52,-117.04", "Paris, France", "0,0"],
)
def test_places_outside_the_usa_are_refused_without_routing(client, stations, osrm, origin):
    r = post(client, {"origin": origin, "destination": "Houston, TX"})
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "unknown_location"
    assert osrm.calls == 0


def test_response_has_route_map_stops_and_cost(client, stations, osrm):
    body = plan(client)
    top = {"plan_id", "origin", "destination", "route", "fuel_stops", "summary", "meta"}
    assert set(body) == top
    assert {"distance_miles", "duration_hours", "geometry", "map_url"} <= set(body["route"])
    assert {"total_gallons", "total_cost", "cheapest_possible_cost", "stop_count"} <= set(
        body["summary"]
    )
    station = next(s for s in body["fuel_stops"] if s["type"] == "station")
    fields = {"name", "city", "state", "location", "route_mile", "price_per_gallon", "gallons"}
    assert fields | {"cost"} <= set(station)


def test_no_leg_is_longer_than_the_tank(client, stations, osrm):
    body = plan(client)
    marks = [mile for mile, _ in fill_points(body)] + [body["route"]["distance_miles"]]
    assert marks[0] == 0
    assert marks == sorted(marks)
    assert max(b - a for a, b in zip(marks[:-1], marks[1:], strict=True)) <= TANK


@pytest.mark.parametrize("penalty", [0, 10, 25, 100])
def test_tank_never_runs_dry_or_overflows(client, stations, osrm, penalty):
    body = plan(client, stop_penalty=penalty)
    end = body["route"]["distance_miles"]
    fuel_miles, here = 0.0, 0.0
    for mile, gallons in list(fill_points(body)) + [(end, 0)]:
        fuel_miles -= mile - here
        assert fuel_miles >= -1, f"ran dry before mile {mile}"
        fuel_miles += gallons * MPG
        assert fuel_miles <= TANK + 1, f"overfilled at mile {mile}"
        here = mile
    assert fuel_miles == pytest.approx(0, abs=1)


def test_fuel_is_priced_from_the_csv_at_its_lowest_listing(client, stations, osrm, csv_prices):
    body = plan(client)
    for stop in body["fuel_stops"]:
        opis = stop["opis_id"] if stop["type"] == "station" else stop["priced_from"]["opis_id"]
        lowest = min(csv_prices[opis])
        assert Decimal(stop["price_per_gallon"]) == lowest.quantize(Decimal("0.001"))
        expected = Decimal(str(stop["gallons"])) * lowest
        assert abs(Decimal(stop["cost"]) - expected) <= Decimal("0.03")


def test_station_listed_three_times_uses_the_cheapest_price(client, stations, osrm, csv_prices):
    marion = next(s for s in plan(client)["fuel_stops"] if s.get("opis_id") == 69861)
    assert sorted(csv_prices[69861]) == [Decimal("2.929"), Decimal("2.999"), Decimal("3.549")]
    assert marion["price_per_gallon"] == "2.929"


def test_total_cost_is_the_sum_of_stops_at_ten_mpg(client, stations, osrm):
    body = plan(client)
    summary = body["summary"]
    assert Decimal(summary["total_cost"]) == sum(Decimal(s["cost"]) for s in body["fuel_stops"])
    assert summary["total_gallons"] == round(body["route"]["distance_miles"] / MPG, 2)
    assert summary["mpg"] == MPG and summary["tank_range_miles"] == TANK


def test_a_bigger_stop_penalty_never_adds_stops(client, stations, osrm):
    runs = [plan(client, stop_penalty=p)["summary"] for p in (0, 10, 25, 100)]
    counts = [s["stop_count"] for s in runs]
    assert counts == sorted(counts, reverse=True)
    assert len({s["cheapest_possible_cost"] for s in runs}) == 1
    assert all(Decimal(s["cheapest_possible_cost"]) <= Decimal(s["total_cost"]) for s in runs)


def test_one_routing_call_covers_plan_repeat_lookup_and_map(client, stations, osrm):
    body = plan(client)
    plan(client)
    client.get(URL, TRIP)
    client.get(f"{URL}{body['plan_id']}/")
    page = client.get(body["route"]["map_url"])
    assert page.status_code == 200
    assert osrm.calls == 1


def test_map_page_draws_the_route_and_every_stop(client, stations, osrm):
    body = plan(client)
    html = client.get(body["route"]["map_url"]).content.decode()
    assert "leaflet" in html
    for stop in body["fuel_stops"]:
        if stop["type"] == "station":
            assert stop["name"].replace("&", "\\u0026") in html


def test_default_plan_is_the_cheapest_fuel_plan(client, stations, osrm):
    default = plan(client)
    explicit = plan(client, stop_penalty=0)
    assert default["summary"]["stop_penalty"] == 0
    assert default["plan_id"] == explicit["plan_id"]
    assert Decimal(default["summary"]["total_cost"]) <= Decimal(
        plan(client, stop_penalty=10)["summary"]["total_cost"]
    )
