import gzip
from decimal import Decimal
from pathlib import Path

import pytest
import requests
from django.conf import settings
from django.core.management import call_command

from planner.models import TripPlan

URL = "/api/v1/plans/"
TRIP = {"origin": "Chicago, IL", "destination": "Houston, TX"}


def post(client, body):
    return client.post(URL, body, content_type="application/json")


def test_plan_chicago_houston(client, stations, osrm):
    r = post(client, TRIP)
    assert r.status_code == 200, r.content
    body = r.json()
    route, summary, stops = body["route"], body["summary"], body["fuel_stops"]
    assert summary["total_gallons"] == pytest.approx(route["distance_miles"] / 10, abs=0.02)
    assert 2 <= summary["stop_count"] <= 6
    assert summary["stop_count"] == sum(s["type"] == "station" for s in stops)
    assert Decimal(summary["cheapest_possible_cost"]) <= Decimal(summary["total_cost"])
    assert sum(Decimal(s["cost"]) for s in stops) == Decimal(summary["total_cost"])
    assert stops[0]["type"] == "start" and stops[0]["route_mile"] == 0
    assert body["meta"]["routing_calls"] == 1 and body["meta"]["cached"] is False
    assert set(body["meta"]["timings_ms"]) == {"routing", "planning"}
    assert route["geometry"]["type"] == "LineString"
    assert 10 < len(route["geometry"]["coordinates"]) < 2000
    assert route["map_url"].endswith(f"/plans/{body['plan_id']}/map/")
    assert osrm.calls == 1


def test_repeat_and_get_form_use_stored_plan(client, stations, osrm):
    first = post(client, TRIP).json()
    again = post(client, TRIP).json()
    via_get = client.get(URL, {"origin": "chicago il", "destination": "Houston, Texas"}).json()
    for body in (again, via_get):
        assert body["plan_id"] == first["plan_id"]
        assert body["meta"]["routing_calls"] == 0 and body["meta"]["cached"] is True
    assert osrm.calls == 1


def test_price_reload_invalidates_stored_plans(client, stations, osrm, tmp_path):
    first = post(client, TRIP).json()
    bought = first["fuel_stops"][-1]["opis_id"]
    csv = Path(settings.DATA_DIR / "fuel-prices-for-be-assessment.csv").read_text().splitlines()
    edited = [
        ln if not ln.startswith(f"{bought},") else ln.rsplit(",", 1)[0] + ",9.999" for ln in csv
    ]
    path = tmp_path / "prices.csv"
    path.write_text("\n".join(edited) + "\n")
    call_command("import_fuel_prices", str(path), verbosity=0)
    second = post(client, TRIP).json()
    assert second["plan_id"] != first["plan_id"]
    assert second["meta"]["routing_calls"] == 0 and osrm.calls == 1
    assert bought not in [s.get("opis_id") for s in second["fuel_stops"]]


def test_get_plan_by_id(client, stations, osrm):
    plan_id = post(client, TRIP).json()["plan_id"]
    r = client.get(f"{URL}{plan_id}/")
    assert r.status_code == 200 and r.json()["plan_id"] == plan_id
    assert client.get(f"{URL}nope/").json()["error"]["code"] == "not_found"


def test_stored_plan_is_served_from_the_database_alone(client, stations, osrm):
    from django.core.cache import cache

    from fueldata.models import _arrays_for

    plan_id = post(client, TRIP).json()["plan_id"]
    assert TripPlan.objects.filter(id=plan_id).exists()
    cache.clear()
    _arrays_for.cache_clear()
    osrm.exc = requests.Timeout()
    assert client.get(f"{URL}{plan_id}/").status_code == 200
    assert post(client, TRIP).json()["meta"]["cached"] is True


@pytest.mark.parametrize(
    "body,code",
    [
        ({"origin": "Chicago, IL"}, "invalid_input"),
        ({"origin": "Springfield", "destination": "Chicago, IL"}, "ambiguous_location"),
        ({"origin": "Toronto, ON", "destination": "Chicago, IL"}, "unknown_location"),
        ({"origin": "43.65,-79.38", "destination": "Chicago, IL"}, "unknown_location"),
        ({"origin": "Chicago, IL", "destination": "chicago, illinois"}, "same_location"),
        ({**TRIP, "stop_penalty": 500}, "invalid_input"),
    ],
)
def test_bad_input(client, stations, osrm, body, code):
    r = post(client, body)
    assert r.status_code == 400
    assert r.json()["error"]["code"] == code
    assert osrm.calls == 0


def test_ambiguous_lists_states(client, stations, osrm):
    msg = post(client, {"origin": "Springfield", "destination": "Chicago, IL"}).json()["error"]
    assert "IL" in msg["message"] and "MO" in msg["message"]


def test_no_route(client, stations, osrm):
    osrm.status, osrm.body = 400, {"code": "NoRoute"}
    r = post(client, TRIP)
    assert r.status_code == 422 and r.json()["error"]["code"] == "no_route"


def test_routing_down(client, stations, osrm):
    osrm.exc = requests.Timeout()
    r = post(client, TRIP)
    assert r.status_code == 502 and r.json()["error"]["code"] == "routing_unavailable"


def test_no_stations_near_start(client, stations, osrm):
    osrm.body = {
        "code": "Ok",
        "routes": [
            {
                "distance": 20000,
                "duration": 1500,
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[-157.858, 21.307], [-157.97, 21.39]],
                },
            }
        ],
    }
    r = post(client, {"origin": "Honolulu, HI", "destination": "21.39,-157.97"})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "no_fuel_coverage"
    assert "500 miles" in r.json()["error"]["message"]


def test_gap_over_range(client, db, osrm, tmp_path):
    path = tmp_path / "two.csv"
    path.write_text(
        "OPIS Truckstop ID,Truckstop Name,Address,City,State,Rack ID,Retail Price\n"
        "1,A,X,Chicago,IL,1,3.1\n2,B,Y,Houston,TX,1,2.9\n"
    )
    call_command("import_fuel_prices", str(path), verbosity=0)
    r = post(client, TRIP)
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == "no_fuel_coverage" and "mile 0" in err["message"]


def test_gzip(client, stations, osrm):
    r = client.post(URL, TRIP, content_type="application/json", HTTP_ACCEPT_ENCODING="gzip")
    assert r["Content-Encoding"] == "gzip"
    assert b"plan_id" in gzip.decompress(r.content)


def test_unexpected_error_is_json(client, stations, monkeypatch):
    from planner import views

    def boom(**kwargs):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(views, "build_plan", boom)
    r = post(client, TRIP)
    assert r.status_code == 500
    assert r.json()["error"]["code"] == "internal_error"
    assert "locked" not in r.json()["error"]["message"]


def test_remote_start_buys_fuel_at_origin(client, stations, osrm):
    osrm.body = {
        "code": "Ok",
        "routes": [
            {
                "distance": 357 * 1609.344,
                "duration": 20000,
                "geometry": {
                    "type": "LineString",
                    "coordinates": [
                        [-116.87, 36.46],
                        [-117.5, 37.8],
                        [-118.6, 38.7],
                        [-119.81, 39.53],
                    ],
                },
            }
        ],
    }
    body = post(client, {"origin": "36.46,-116.87", "destination": "Reno, NV"}).json()
    start = body["fuel_stops"][0]
    assert start["type"] == "start" and start["gallons"] > 0
    assert start["priced_from"]["distance_miles"] <= 75
    assert body["summary"]["total_gallons"] == pytest.approx(35.7, abs=0.02)


def test_cheapest_never_above_total(client, stations, osrm):
    s = post(client, {**TRIP, "stop_penalty": 0}).json()["summary"]
    assert Decimal(s["cheapest_possible_cost"]) <= Decimal(s["total_cost"])


def test_coordinate_origin_is_echoed_normalized(client, stations, osrm):
    body = post(
        client, {"origin": {"lat": 41.84, "lng": -87.68, "x": "junk"}, "destination": "Houston, TX"}
    ).json()
    assert body["origin"] == "41.84,-87.68"
    html = client.get(body["route"]["map_url"]).content.decode()
    assert "junk" not in html and "41.84,-87.68 to Houston, TX" in html


def test_plan_by_id_has_meta(client, stations, osrm):
    plan_id = post(client, TRIP).json()["plan_id"]
    meta = client.get(f"{URL}{plan_id}/").json()["meta"]
    assert meta["routing_calls"] == 0 and meta["cached"] is True


@pytest.mark.parametrize("stretch", [1.0, 1.0007, 1.0013, 1.0021, 1.0034, 1.0047, 1.0055])
def test_total_gallons_is_distance_over_mpg(client, stations, osrm, stretch):
    osrm.body["routes"][0]["distance"] *= stretch
    body = post(client, TRIP).json()
    miles = osrm.body["routes"][0]["distance"] / 1609.344
    assert body["summary"]["total_gallons"] == round(miles / 10, 2)


LA_TO_PHOENIX = {
    "code": "Ok",
    "routes": [
        {
            "distance": 373 * 1609.344,
            "duration": 20000,
            "geometry": {
                "type": "LineString",
                "coordinates": [[-118.24, 34.05], [-116.5, 34.3], [-114.6, 34.8], [-112.07, 33.45]],
            },
        }
    ],
}


def test_start_far_from_any_station_is_estimated_not_refused(client, stations, osrm):
    osrm.body = LA_TO_PHOENIX
    r = post(client, {"origin": "Los Angeles, CA", "destination": "Phoenix, AZ"})
    assert r.status_code == 200, r.content
    start = r.json()["fuel_stops"][0]
    assert start["type"] == "start"
    assert start["priced_from"]["estimated"] is True
    assert start["priced_from"]["distance_miles"] > 75


def test_start_near_station_is_not_estimated(client, stations, osrm):
    start = post(client, TRIP).json()["fuel_stops"][0]
    assert start["type"] == "start" and start["priced_from"]["estimated"] is False


def test_no_fuel_anywhere_near_start_skips_routing(client, stations, osrm):
    r = post(client, {"origin": "Honolulu, HI", "destination": "Pearl City, HI"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "no_fuel_coverage"
    assert osrm.calls == 0


def test_cached_plan_echoes_this_callers_input(client, stations, osrm):
    post(client, {"origin": "chicago   il", "destination": "Houston, TX"})
    body = post(client, TRIP).json()
    assert body["meta"]["cached"] is True
    assert body["origin"] == "Chicago, IL"


def test_huge_body_is_413(client, db):
    r = client.post(URL, '{"origin": "' + "x" * 3_000_000 + '"}', content_type="application/json")
    assert r.status_code == 413
    assert r.json()["error"]["code"] == "too_large"


def test_deeply_nested_json_is_400(client, db):
    r = client.post(
        URL, '{"origin": ' + "[" * 100_000 + "]" * 100_000 + "}", content_type="application/json"
    )
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "parse_error"


def test_boolean_penalty_rejected(client, stations, osrm):
    r = post(client, {**TRIP, "stop_penalty": True})
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_input"


def test_place_data_change_gives_new_plans(client, stations, osrm, monkeypatch):
    from fueldata import places

    first = post(client, TRIP).json()["plan_id"]
    monkeypatch.setattr(places, "data_digest", lambda: "changed")
    call_command("import_fuel_prices", verbosity=0)
    assert post(client, TRIP).json()["plan_id"] != first


def test_changing_only_the_penalty_reuses_the_route(client, stations, osrm):
    first = post(client, TRIP).json()
    second = post(client, {**TRIP, "stop_penalty": 25}).json()
    assert second["plan_id"] != first["plan_id"]
    assert second["meta"]["routing_calls"] == 0 and second["meta"]["cached"] is False
    assert second["route"] == {**first["route"], "map_url": second["route"]["map_url"]}
    assert osrm.calls == 1


def test_routing_failure_is_not_cached(client, stations, osrm):
    osrm.exc = requests.Timeout()
    assert post(client, TRIP).status_code == 502
    osrm.exc = None
    assert post(client, TRIP).status_code == 200
    assert osrm.calls == 2


def test_plan_requests_are_rate_limited(client, stations, osrm, settings):
    settings.PLAN_RATE_LIMIT = "2/min"
    assert [post(client, TRIP).status_code for _ in range(3)] == [200, 200, 429]
    r = post(client, TRIP)
    assert r.json()["error"]["code"] == "throttled" and "Retry-After" in r
    assert client.get("/health/").status_code == 200


def test_floor_is_never_above_the_plan_it_is_shown_with():
    from planner.optimizer import FuelPlan, Node, Purchase
    from planner.service import floor_total

    def fuel_plan(*costs):
        node = Node(0, 3.0, 0)
        return FuelPlan([Purchase(node, c / 3, c) for c in costs], 0, sum(costs))

    assert floor_total(fuel_plan(56.46, 56.46), fuel_plan(112.93)) == Decimal("112.92")
    assert floor_total(fuel_plan(120.0), fuel_plan(112.93)) == Decimal("112.93")


def test_penalties_that_print_alike_get_their_own_plans(client, stations, osrm):
    first = post(client, {**TRIP, "stop_penalty": 12.3456789}).json()
    second = post(client, {**TRIP, "stop_penalty": 12.34571}).json()
    assert first["plan_id"] != second["plan_id"]
    assert second["summary"]["stop_penalty"] == 12.34571


def test_no_stations_loaded_is_a_server_problem(client, stations, osrm):
    from fueldata.models import Station, _arrays_for

    Station.objects.all().delete()
    _arrays_for.cache_clear()
    try:
        r = post(client, TRIP)
    finally:
        _arrays_for.cache_clear()
    assert r.status_code == 503 and r.json()["error"]["code"] == "no_station_data"
    assert osrm.calls == 0


def test_health_check_host_is_always_allowed(monkeypatch):
    from importlib import reload

    from fuelplanner import settings as project_settings

    monkeypatch.setenv("ALLOWED_HOSTS", "api.example.com")
    try:
        assert reload(project_settings).ALLOWED_HOSTS == ["api.example.com", "127.0.0.1"]
    finally:
        monkeypatch.undo()
        reload(project_settings)


def test_rate_limit_ignores_a_forged_forwarded_for(client, stations, osrm, settings):
    settings.PLAN_RATE_LIMIT = "2/min"
    codes = [
        client.post(
            URL, TRIP, content_type="application/json", HTTP_X_FORWARDED_FOR=f"10.0.0.{i}"
        ).status_code
        for i in range(3)
    ]
    assert codes == [200, 200, 429]


def test_unknown_url_gets_the_json_error_shape(client, db):
    r = client.get("/api/plans/")
    assert r.status_code == 404 and r["Content-Type"] == "application/json"
    assert r.json()["error"]["code"] == "not_found"
    assert "/api/v1/plans/" in r.json()["error"]["message"]


def test_negative_zero_penalty_is_the_default_plan(client, stations, osrm):
    first = post(client, TRIP).json()
    second = client.post(
        URL,
        '{"origin": "Chicago, IL", "destination": "Houston, TX", "stop_penalty": -0.0}',
        content_type="application/json",
    ).json()
    assert second["plan_id"] == first["plan_id"]
    assert str(second["summary"]["stop_penalty"]) == "0.0"


def test_plan_detail_meta_has_the_same_fields(client, stations, osrm):
    plan_id = post(client, TRIP).json()["plan_id"]
    meta = client.get(f"{URL}{plan_id}/").json()["meta"]
    assert set(meta) == {"routing_calls", "cached", "elapsed_ms"} and meta["routing_calls"] == 0


def test_coordinate_names_keep_their_digits():
    from planner.service import display_name

    assert display_name("47.6062,-122.3321", (47.6062, -122.3321)) == "47.6062,-122.3321"
    assert display_name({"lat": 41.0, "lng": -87.5}, (41.0, -87.5)) == "41,-87.5"
