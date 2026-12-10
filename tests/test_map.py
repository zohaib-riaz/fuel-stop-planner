from planner import routing


def test_map_renders_stored_plan_without_routing(client, stations, osrm, monkeypatch):
    body = client.post(
        "/api/v1/plans/",
        {"origin": "Chicago, IL", "destination": "Houston, TX"},
        content_type="application/json",
    ).json()

    def no_network(*args, **kwargs):
        raise AssertionError("map page must not call the routing service")

    monkeypatch.setattr(routing.requests, "get", no_network)
    r = client.get(body["route"]["map_url"])
    assert r.status_code == 200
    html = r.content.decode()
    assert 'id="plan-data"' in html
    assert body["fuel_stops"][-1]["name"] in html
    assert "leaflet" in html.lower()


def test_unknown_plan_map_is_404(client, db):
    r = client.get("/plans/does-not-exist/map/")
    assert r.status_code == 404
    assert "not found" in r.content.decode().lower()


def test_map_url_is_absolute(client, stations, osrm):
    body = client.post(
        "/api/v1/plans/",
        {"origin": "Chicago, IL", "destination": "Houston, TX"},
        content_type="application/json",
    ).json()
    assert body["route"]["map_url"].startswith("http://testserver/plans/")


def test_map_sends_origin_to_tile_server(client, db):
    r = client.get("/plans/does-not-exist/map/")
    assert r["Referrer-Policy"] == "strict-origin-when-cross-origin"


def test_map_page_cannot_be_framed(client, stations, osrm):
    body = client.post(
        "/api/v1/plans/",
        {"origin": "Chicago, IL", "destination": "Houston, TX"},
        content_type="application/json",
    ).json()
    assert client.get(body["route"]["map_url"])["X-Frame-Options"] == "DENY"
