def test_health_reports_ok(client, db):
    r = client.get("/health/")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "stations": 0}
