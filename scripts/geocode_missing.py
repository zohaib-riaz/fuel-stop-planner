"""One-off: geocode station towns the Census files don't list, via OSM Nominatim.

Appends to data/place_aliases.csv, which the app reads at startup. Runtime never calls
Nominatim. Respects the 1 request/second usage policy.
"""

import csv
import sys
import time
from pathlib import Path

import django
import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def main():
    import os

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "fuelplanner.settings")
    django.setup()
    from django.conf import settings

    from fueldata.places import STATES, get_places

    places = get_places()
    with open(settings.DATA_DIR / "fuel-prices-for-be-assessment.csv", newline="") as fh:
        pairs = {(r["City"].strip(), r["State"].strip()) for r in csv.DictReader(fh)}
    missing = sorted(p for p in pairs if p[1] in STATES and places.find(*p) is None)

    out = []
    for city, state in missing:
        r = requests.get(
            "https://nominatim.openstreetmap.org/search",
            params={
                "city": city,
                "state": STATES[state],
                "country": "us",
                "format": "jsonv2",
                "addressdetails": 1,
                "limit": 1,
            },
            headers={"User-Agent": "fuel-stop-planner-data-build/1.0"},
            timeout=20,
        )
        time.sleep(1.1)
        hits = r.json() if r.ok else []
        if hits and hits[0]["address"].get("ISO3166-2-lvl4") == f"US-{state}":
            out.append(
                (city, state, round(float(hits[0]["lat"]), 6), round(float(hits[0]["lon"]), 6))
            )
        else:
            print(f"not found: {city}, {state}")

    path = settings.DATA_DIR / "place_aliases.csv"
    is_new = not path.exists()
    with open(path, "a", newline="") as fh:
        w = csv.writer(fh)
        if is_new:
            w.writerow(["city", "state", "lat", "lng"])
        w.writerows(out)
    print(f"{len(out)}/{len(missing)} geocoded")


if __name__ == "__main__":
    main()
