import csv

import pytest
from django.conf import settings

from fueldata.places import (
    STATES,
    AmbiguousPlace,
    LocationError,
    normalize_name,
    parse_location,
)


def test_city_state_forms(places):
    a = places.lookup("Chicago, IL")
    assert a == places.lookup("chicago, illinois") == places.lookup("Chicago IL")
    assert abs(a[0] - 41.88) < 0.2 and abs(a[1] + 87.63) < 0.2


def test_saint_and_punctuation(places):
    assert places.find("St. Louis", "MO") == places.find("Saint Louis", "MO")
    assert places.find("Winston Salem", "NC") == places.find("Winston-Salem", "NC")
    assert places.find("S Coffeyville", "OK") is not None


def test_township_fallback(places):
    assert places.find("Cherry Hill Township", "NJ") is not None
    assert places.find("Edison", "NJ") is not None


def test_normalize_name():
    assert normalize_name("St. Louis") == normalize_name("SAINT LOUIS")
    assert normalize_name("O'Fallon") == "OFALLON"
    assert normalize_name("S Coffeyville") == "SOUTHCOFFEYVILLE"


def test_ambiguous_bare_city(places):
    with pytest.raises(AmbiguousPlace) as e:
        places.lookup("Springfield")
    assert "IL" in e.value.states and "MO" in e.value.states


def test_unknown_place(places):
    with pytest.raises(LocationError):
        places.lookup("Toronto, ON")
    with pytest.raises(LocationError):
        places.lookup("Nowhereville, TX")


def test_coordinates_and_bounds():
    assert parse_location("41.88,-87.63") == (41.88, -87.63)
    assert parse_location({"lat": 61.2, "lng": -149.9}) == (61.2, -149.9)
    for bad in ("43.65,-79.38", "19.43,-99.13", "30.0,-40.0", "95,10"):
        with pytest.raises(LocationError):
            parse_location(bad)


def test_station_cities_resolve(places):
    with open(settings.DATA_DIR / "fuel-prices-for-be-assessment.csv", newline="") as fh:
        pairs = {(r["City"].strip(), r["State"].strip()) for r in csv.DictReader(fh)}
    us = [p for p in pairs if p[1] in STATES]
    missed = [p for p in us if places.find(*p) is None]
    assert sorted(missed) == [("Mc Alpin", "FL")]


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Georgetown, GA", (31.98, -81.23)),
        ("Sunnyside, CA", (36.73, -119.69)),
        ("East Lake, FL", (28.11, -82.69)),
    ],
)
def test_consolidated_prefix_does_not_shadow_real_town(places, text, expected):
    lat, lng = places.lookup(text)
    assert (lat, lng) == pytest.approx(expected, abs=0.1)


def test_same_name_far_apart_is_not_guessed(places):
    assert places.find("Lakeview", "AL") is None
    assert places.find("Mount Olive", "AL") is None
    with pytest.raises(LocationError, match="several places"):
        places.lookup("Lakeview, AL")


@pytest.mark.parametrize(
    "lat,lng",
    [(32.50, -117.00), (42.30, -83.03), (49.10, -122.80), (40.35, -73.70), (45.50, -73.57)],
)
def test_points_across_the_border_or_at_sea_are_rejected(lat, lng):
    with pytest.raises(LocationError, match="outside the USA"):
        parse_location(f"{lat},{lng}")


@pytest.mark.parametrize(
    "lat,lng",
    [
        (24.555, -81.78),
        (25.79, -80.13),
        (42.33, -83.05),
        (32.555, -117.04),
        (48.99, -122.75),
        (47.61, -122.33),
        (61.22, -149.9),
        (21.31, -157.86),
        (44.39, -68.2),
    ],
)
def test_border_and_coastal_us_points_are_accepted(lat, lng):
    assert parse_location(f"{lat},{lng}") == (lat, lng)


@pytest.mark.parametrize("value", [{"lat": True, "lng": -87.6}, {"lat": 41.8, "lng": False}])
def test_boolean_coordinates_rejected(value):
    with pytest.raises(LocationError):
        parse_location(value)


def test_long_input_not_echoed_in_full():
    with pytest.raises(LocationError) as e:
        parse_location("x" * 5000 + ", TX")
    assert len(str(e.value)) < 300


@pytest.mark.parametrize("lat", [10**400, -(10**400)])
def test_huge_integer_coordinate_is_a_location_error(lat):
    with pytest.raises(LocationError):
        parse_location({"lat": lat, "lng": -87.6})


@pytest.mark.parametrize(
    "text",
    ["Chicago, IL, USA", "Chicago, IL, US", "Chicago IL USA", "Chicago, Illinois, United States"],
)
def test_trailing_country_is_ignored(places, text):
    assert places.lookup(text) == places.lookup("Chicago, IL")


@pytest.mark.parametrize(
    "city,state",
    [
        ("Casco", "MI"),
        ("Fairfield", "NJ"),
        ("Lewis", "NY"),
        ("Liberty", "PA"),
        ("Monroe Township", "NJ"),
        ("Newburg", "PA"),
        ("Taylor", "MO"),
        ("Wilmington", "IL"),
    ],
)
def test_alias_settles_a_name_shared_by_far_apart_places(places, city, state):
    # Each alias was checked against the station's highway exit in the price CSV.
    alias = next(
        (float(r["lat"]), float(r["lng"]))
        for r in csv.DictReader(open(settings.DATA_DIR / "place_aliases.csv"))
        if normalize_name(r["city"]) == normalize_name(city) and r["state"] == state
    )
    assert places.find(city, state) == pytest.approx(alias, abs=1e-6)


def test_bare_name_prefers_the_city_over_a_census_place_elsewhere(places):
    lat, lng = places.lookup("New York")
    assert lat == pytest.approx(40.7, abs=0.2) and lng == pytest.approx(-74.0, abs=0.2)
