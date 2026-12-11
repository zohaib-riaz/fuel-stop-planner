"""Loads the fuel price CSV into the database."""

import csv
import hashlib
from decimal import Decimal, InvalidOperation
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from fueldata import places as place_data
from fueldata.models import PriceSnapshot, Station
from fueldata.places import STATES, get_places


class Command(BaseCommand):
    """US stations only, lowest price per OPIS ID, located offline. Run once after setup."""

    help = "Load the fuel price CSV, drop non-US rows, dedupe by OPIS ID and geocode cities."

    def add_arguments(self, parser):
        parser.add_argument(
            "path", nargs="?", default=str(settings.DATA_DIR / "fuel-prices-for-be-assessment.csv")
        )

    def handle(self, path, **options):
        try:
            raw = Path(path).read_bytes()
        except OSError as e:
            raise CommandError(e) from e

        stations = {}
        rows = 0
        for r in csv.DictReader(raw.decode("utf-8-sig").splitlines()):
            rows += 1
            if None in r.values():
                continue
            state = r["State"].strip()
            if state not in STATES:
                continue
            try:
                opis_id, price = int(r["OPIS Truckstop ID"]), Decimal(r["Retail Price"].strip())
            except (ValueError, InvalidOperation):
                continue
            if not price.is_finite() or price <= 0:
                continue
            if opis_id in stations and stations[opis_id].price <= price:
                continue
            stations[opis_id] = Station(
                opis_id=opis_id,
                name=r["Truckstop Name"].strip(),
                address=r["Address"].strip(),
                city=r["City"].strip(),
                state=state,
                price=price,
            )
        if not stations:
            raise CommandError(f"No US stations found in {path}")

        places = get_places()
        for s in stations.values():
            s.lat, s.lng = places.find(s.city, s.state) or (None, None)
        matched = sum(s.lat is not None for s in stations.values())

        with transaction.atomic():
            Station.objects.bulk_create(
                stations.values(),
                update_conflicts=True,
                unique_fields=["opis_id"],
                update_fields=["name", "address", "city", "state", "price", "lat", "lng"],
            )
            Station.objects.exclude(opis_id__in=stations).delete()
            PriceSnapshot.objects.create(
                version=hashlib.sha1(raw + place_data.data_digest().encode()).hexdigest(),
                station_count=len(stations),
                matched_count=matched,
            )

        self.stdout.write(
            f"{rows} rows -> {len(stations)} US stations, "
            f"{matched} located ({matched / len(stations):.2%})"
        )
