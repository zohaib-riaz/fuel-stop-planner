import pytest


def test_health_reports_ok(client, db):
    r = client.get("/health/")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
    assert r.json()["stations"] > 6000


def test_settings_are_checked(monkeypatch):
    from importlib import reload

    from django.core.exceptions import ImproperlyConfigured

    from fuelplanner import settings as project_settings

    try:
        monkeypatch.setenv("ALLOWED_HOSTS", "localhost, api.example.com")
        assert reload(project_settings).ALLOWED_HOSTS == [
            "localhost",
            "api.example.com",
            "127.0.0.1",
        ]
        monkeypatch.setenv("STOP_PENALTY_USD", "-5")
        with pytest.raises(ImproperlyConfigured):
            reload(project_settings)
    finally:
        monkeypatch.undo()
        reload(project_settings)
