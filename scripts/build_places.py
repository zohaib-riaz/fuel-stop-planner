"""Build data/us_places.csv from the Census Gazetteer files.

Download 2025_Gaz_place_national.zip and 2025_Gaz_cousubs_national.zip from
https://www.census.gov/geographies/reference-files/time-series/geo/gazetteer-files.html
then run: python scripts/build_places.py <place.txt> <cousubs.txt>
"""

import csv
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "data" / "us_places.csv"


def rows(path, kind):
    with open(path, encoding="utf-8") as fh:
        reader = csv.DictReader(fh, delimiter="|")
        reader.fieldnames = [f.strip() for f in reader.fieldnames]
        for r in reader:
            if kind == "cousub" and not r["NAME"].strip().endswith((" township", " town")):
                continue
            yield r["USPS"], r["NAME"].strip(), kind, r["INTPTLAT"].strip(), r["INTPTLONG"].strip()


def main(place_path, cousub_path):
    with open(OUT, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["state", "name", "kind", "lat", "lng"])
        w.writerows(rows(place_path, "place"))
        w.writerows(rows(cousub_path, "cousub"))


if __name__ == "__main__":
    main(*sys.argv[1:3])
