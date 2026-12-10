from decimal import Decimal
from pathlib import Path

import pytest
from django.core.management import call_command

from fueldata.models import PriceSnapshot, Station, current_version, load_station_arrays

SMALL = str(Path(__file__).parent / "fixtures" / "prices_small.csv")


@pytest.fixture
def imported(db):
    call_command("import_fuel_prices", SMALL, verbosity=0)


def test_import_dedupes_and_skips_canada(imported):
    assert Station.objects.count() == 5
    assert Station.objects.get(opis_id=20).price == Decimal("3.799")
    assert not Station.objects.filter(state="ON").exists()
    snap = PriceSnapshot.objects.latest("loaded_at")
    assert (snap.station_count, snap.matched_count) == (5, 4)


def test_full_price_precision_kept(imported):
    assert Station.objects.get(opis_id=7).price == Decimal("3.00733333")


def test_reimport_is_idempotent_and_changes_version(imported, tmp_path):
    v1 = current_version()
    call_command("import_fuel_prices", SMALL, verbosity=0)
    assert current_version() == v1
    edited = tmp_path / "p.csv"
    edited.write_text(Path(SMALL).read_text().replace("3.0\n", "2.5\n"))
    call_command("import_fuel_prices", str(edited), verbosity=0)
    assert current_version() != v1
    assert Station.objects.count() == 5
    assert Station.objects.get(opis_id=52).price == Decimal("2.5")


def test_station_arrays_only_matched(imported):
    arrays = load_station_arrays()
    assert len(arrays.prices) == 4
    assert 44 not in arrays.ids


def test_health_counts_matched_stations(imported, client):
    assert client.get("/health/").json() == {"status": "ok", "stations": 4}
