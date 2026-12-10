import json
from pathlib import Path

import pytest
from django.core.cache import cache
from django.core.management import call_command

from fueldata.places import get_places
from planner import routing

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="session")
def places():
    return get_places()


@pytest.fixture(scope="session")
def django_db_setup(django_db_setup, django_db_blocker):
    with django_db_blocker.unblock():
        call_command("import_fuel_prices", verbosity=0)


@pytest.fixture(autouse=True)
def fresh_rate_limits():
    cache.clear()


@pytest.fixture
def stations(db):
    return None


class FakeOSRM:
    def __init__(self, body=None, status=200, exc=None):
        self.body = body or json.loads((FIXTURES / "osrm_chicago_houston.json").read_text())
        self.status, self.exc, self.calls = status, exc, 0

    def __call__(self, url, params=None, timeout=None):
        self.calls += 1
        if self.exc:
            raise self.exc
        return self

    @property
    def status_code(self):
        return self.status

    def json(self):
        return self.body


@pytest.fixture
def osrm(monkeypatch):
    fake = FakeOSRM()
    monkeypatch.setattr(routing.requests, "get", fake)
    return fake
