import csv
import math
import re
import unicodedata
from collections import defaultdict
from functools import cache

import numpy as np
from django.conf import settings
from scipy.spatial import cKDTree

EARTH_RADIUS_MILES = 3958.8
USA_TOLERANCE_MILES = 25
SAME_PLACE_MILES = 15

STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California",
    "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia",
    "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois",
    "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
    "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota",
    "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York",
    "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon",
    "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota",
    "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VA": "Virginia",
    "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming",
}  # fmt: skip
STATE_BY_NAME = {name.upper(): code for code, name in STATES.items()}

ABBREVIATIONS = {"ST": "SAINT", "STE": "SAINTE", "FT": "FORT", "MT": "MOUNT"}
COMPASS = {"N": "NORTH", "S": "SOUTH", "E": "EAST", "W": "WEST"}
NAME_SUFFIX = re.compile(
    r"\s+(city|town|village|CDP|CCD|borough|municipality|plantation|township|charter township|"
    r"city and borough|unified government|metropolitan government|consolidated government|"
    r"urban county)$"
)
COORDS = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$")

PLACE, CDP, TOWNSHIP, ALIAS = 0, 1, 2, 3


class LocationError(ValueError):
    code = "unknown_location"


class AmbiguousPlace(LocationError):
    code = "ambiguous_location"

    def __init__(self, name, states):
        self.states = states
        super().__init__(
            f"'{name}' exists in several states ({', '.join(states)}). "
            f"Add the state, e.g. '{name}, {states[0]}'."
        )


def normalize_name(text):
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    words = re.sub(r"[^A-Z0-9 ]+", " ", text.upper().replace("'", "")).split()
    if len(words) > 1 and words[0] in COMPASS:
        words[0] = COMPASS[words[0]]
    return "".join(ABBREVIATIONS.get(w, w) for w in words)


def name_keys(name, keep_suffix=False):
    """Names a Gazetteer row answers to. Townships keep the suffixed form too, so
    'Monroe Township, NJ' matches; consolidated cities also answer to their first part
    ('Nashville-Davidson metropolitan government (balance)' -> Nashville)."""
    base = name.removesuffix(" (balance)")
    short = NAME_SUFFIX.sub("", base)
    keys = {short}
    if keep_suffix:
        keys.add(base)
    if base != name or short != base and "-" in short or re.search(r"-.+ (County|Parish)$", short):
        keys.add(re.split(r"[-/]", short)[0])
    return {normalize_name(k) for k in keys}


def to_xyz(lat, lng):
    lat, lng = np.radians(lat), np.radians(lng)
    return np.column_stack([np.cos(lat) * np.cos(lng), np.cos(lat) * np.sin(lng), np.sin(lat)])


def chord(miles):
    return 2 * math.sin(miles / EARTH_RADIUS_MILES / 2)


def state_code(text):
    key = re.sub(r"[^A-Z ]", "", text.upper()).strip()
    if key.replace(" ", "") in STATES:
        return key.replace(" ", "")
    return STATE_BY_NAME.get(" ".join(key.split()))


class PlaceIndex:
    def __init__(self, path, aliases_path=None):
        self._entries = defaultdict(list)
        lats, lngs = [], []
        with open(path, newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                lat, lng = float(row["lat"]), float(row["lng"])
                lats.append(lat)
                lngs.append(lng)
                name = row["name"]
                township = row["kind"] == "cousub"
                rank = TOWNSHIP if township else CDP if name.endswith(" CDP") else PLACE
                for key in name_keys(name, keep_suffix=township):
                    self._entries[(row["state"], key)].append((rank, lat, lng))
        if aliases_path:
            with open(aliases_path, newline="", encoding="utf-8") as fh:
                for row in csv.DictReader(fh):
                    key = (row["state"], normalize_name(row["city"]))
                    self._entries[key].append((ALIAS, float(row["lat"]), float(row["lng"])))
        self._tree = cKDTree(to_xyz(np.array(lats), np.array(lngs)))

    def is_state(self, code):
        return code in STATES

    def find(self, city, state):
        code = state_code(state)
        if not code:
            return None
        return self._resolve(self._entries.get((code, normalize_name(city)), []))

    def lookup(self, text):
        text = text.strip()
        if "," in text:
            city, _, state = text.rpartition(",")
            return self._found(self.find(city, state), text)
        words = text.split()
        for n in (1, 2, 3):
            if len(words) > n and state_code(" ".join(words[-n:])):
                hit = self.find(" ".join(words[:-n]), " ".join(words[-n:]))
                if hit:
                    return hit
        key = normalize_name(text)
        matches = {}
        for code in STATES:
            entries = [e for e in self._entries.get((code, key), []) if e[0] < TOWNSHIP]
            if entries and (hit := self._resolve(entries)):
                matches[code] = hit
        if len(matches) > 1:
            raise AmbiguousPlace(text, sorted(matches))
        return self._found(next(iter(matches.values()), None), text)

    def in_usa(self, lat, lng):
        dist, _ = self._tree.query(to_xyz(np.array([lat]), np.array([lng]))[0])
        return dist <= chord(USA_TOLERANCE_MILES)

    @staticmethod
    def _resolve(entries):
        for rank in sorted({e[0] for e in entries}):
            pts = np.array([(lat, lng) for r, lat, lng in entries if r == rank])
            if np.ptp(pts[:, 0]) * 69 + np.ptp(pts[:, 1]) * 53 <= SAME_PLACE_MILES:
                lat, lng = pts.mean(axis=0)
                return round(float(lat), 6), round(float(lng), 6)
        return None

    @staticmethod
    def _found(hit, text):
        if hit is None:
            raise LocationError(f"Could not find '{text}'. Use 'City, ST' or 'lat,lng'.")
        return hit


@cache
def get_places():
    return PlaceIndex(settings.DATA_DIR / "us_places.csv", settings.DATA_DIR / "place_aliases.csv")


def parse_location(value):
    if isinstance(value, dict):
        try:
            lat, lng = float(value["lat"]), float(value["lng"])
        except (KeyError, TypeError, ValueError):
            raise LocationError("Coordinates need numeric 'lat' and 'lng'.") from None
    elif isinstance(value, str) and (m := COORDS.match(value)):
        lat, lng = float(m[1]), float(m[2])
    elif isinstance(value, str) and value.strip():
        return get_places().lookup(value)
    else:
        raise LocationError("Location must be 'City, ST', 'lat,lng' or {'lat', 'lng'}.")
    if not (-90 <= lat <= 90 and -180 <= lng <= 180) or not get_places().in_usa(lat, lng):
        raise LocationError(f"{lat},{lng} is outside the USA.")
    return lat, lng
