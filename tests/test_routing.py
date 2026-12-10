import json
from pathlib import Path

import pytest
import requests

from planner import routing
from planner.routing import NoRouteError, RoutingUnavailable, fetch_route

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "osrm_chicago_houston.json").read_text())
CHICAGO, HOUSTON = (41.837045, -87.684939), (29.7863, -95.3863)


class FakeResponse:
    def __init__(self, status, body):
        self.status_code = status
        self._body = body

    def json(self):
        if isinstance(self._body, str):
            raise ValueError("not json")
        return self._body


@pytest.fixture
def calls(monkeypatch):
    log = []

    def install(response=None, exc=None):
        def fake_get(url, params=None, timeout=None):
            log.append((url, params, timeout))
            if exc:
                raise exc
            return response

        monkeypatch.setattr(routing.requests, "get", fake_get)
        return log

    return install


def test_parses_route(calls):
    log = calls(FakeResponse(200, FIXTURE))
    route = fetch_route(CHICAGO, HOUSTON)
    assert route.points.shape[0] > 1000 and route.points.shape[1] == 2
    assert route.points[0][0] == pytest.approx(41.8, abs=0.2)
    assert route.distance_miles == pytest.approx(1083, abs=2)
    assert route.duration_hours > 15
    url, params, timeout = log[0]
    assert len(log) == 1
    assert url.endswith("/route/v1/driving/-87.684939,41.837045;-95.3863,29.7863")
    assert params == {"overview": "full", "geometries": "geojson"}
    assert timeout == 10


def test_no_route(calls):
    calls(FakeResponse(400, {"code": "NoRoute", "message": "Impossible route"}))
    with pytest.raises(NoRouteError):
        fetch_route(CHICAGO, HOUSTON)


@pytest.mark.parametrize(
    "response,exc",
    [
        (None, requests.Timeout()),
        (None, requests.ConnectionError()),
        (FakeResponse(503, "<html>busy</html>"), None),
        (FakeResponse(200, {"code": "Ok", "routes": []}), None),
    ],
)
def test_provider_failures(calls, response, exc):
    calls(response, exc)
    with pytest.raises(RoutingUnavailable):
        fetch_route(CHICAGO, HOUSTON)


@pytest.mark.parametrize(
    "body",
    [
        [1],
        {"code": "Ok", "routes": [{}]},
        {"code": "Ok", "routes": "x"},
        {
            "code": "Ok",
            "routes": [{"distance": 10, "duration": 1, "geometry": {"coordinates": []}}],
        },
    ],
)
def test_malformed_payloads(calls, body):
    calls(FakeResponse(200, body))
    with pytest.raises(RoutingUnavailable):
        fetch_route(CHICAGO, HOUSTON)
