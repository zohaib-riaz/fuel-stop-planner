"""Offline place lookup: turns 'City, ST' or 'lat,lng' into coordinates inside the USA."""

import csv
import hashlib
import json
import math
import re
import unicodedata
from collections import defaultdict
from functools import cache
from pathlib import Path

import numpy as np
from django.conf import settings

from planner.geo import MILES_PER_DEG_LAT

BORDER_TOLERANCE_MILES = 1
MAX_INPUT_LENGTH = 200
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

PLACE, CDP, TOWNSHIP, ALIAS, PREFIX = 0, 1, 2, 3, 4


class LocationError(ValueError):
    """The place can't be found or is outside the USA."""

    code = "unknown_location"


class AmbiguousPlace(LocationError):
    """A bare city name that exists in several states."""

    code = "ambiguous_location"

    def __init__(self, name, states):
        self.states = states
        super().__init__(
            f"'{name}' exists in several states ({', '.join(states)}). "
            f"Add the state, e.g. '{name}, {states[0]}'."
        )


def normalize_name(text):
    """Key for comparing place names: ignores case, accents, spaces and punctuation, and
    treats short forms like 'St' and 'Saint' the same."""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    words = re.sub(r"[^A-Z0-9 ]+", " ", text.upper().replace("'", "")).split()
    if len(words) > 1 and words[0] in COMPASS:
        words[0] = COMPASS[words[0]]
    return "".join(ABBREVIATIONS.get(w, w) for w in words)


def name_keys(name, keep_suffix=False):
    """Names a Gazetteer row answers to, as {key: is_prefix}. Townships keep the suffixed
    form too, so 'Monroe Township, NJ' matches; consolidated cities also answer to their
    first part ('Nashville-Davidson metropolitan government (balance)' -> Nashville), but
    only when no real place has that name."""
    base = name.removesuffix(" (balance)")
    short = NAME_SUFFIX.sub("", base)
    keys = {normalize_name(short): False}
    if keep_suffix:
        keys[normalize_name(base)] = False
    if (
        base != name
        or (short != base and "-" in short)
        or re.search(r"-.+ (County|Parish)$", short)
    ):
        keys.setdefault(normalize_name(re.split(r"[-/]", short)[0]), True)
    return keys


def state_code(text):
    """Two-letter code from a code or a full state name, or None."""
    key = re.sub(r"[^A-Z ]", "", text.upper()).strip()
    if key.replace(" ", "") in STATES:
        return key.replace(" ", "")
    return STATE_BY_NAME.get(" ".join(key.split()))


SEVERAL = object()
COUNTRY_SUFFIX = re.compile(
    r"[,\s]+(u\.?s\.?a?\.?|united states(?: of america)?)\s*$", re.IGNORECASE
)


class Border:
    """US land boundary (Census cartographic file), with a small tolerance for the
    generalised coastline."""

    def __init__(self, path):
        rings = [np.array(r) for r in json.loads(Path(path).read_text())]
        self._edges = np.vstack([np.hstack([r[:-1], r[1:]]) for r in rings])

    def contains(self, lat, lng):
        x1, y1, x2, y2 = self._edges.T
        crosses = (y1 > lat) != (y2 > lat)
        with np.errstate(divide="ignore", invalid="ignore"):
            at = x1 + (lat - y1) * (x2 - x1) / (y2 - y1)
        if np.count_nonzero(crosses & (lng < at)) % 2:
            return True
        kx = math.cos(math.radians(lat)) * MILES_PER_DEG_LAT
        ax, ay = (x1 - lng) * kx, (y1 - lat) * MILES_PER_DEG_LAT
        bx, by = (x2 - lng) * kx, (y2 - lat) * MILES_PER_DEG_LAT
        dx, dy = bx - ax, by - ay
        with np.errstate(divide="ignore", invalid="ignore"):
            u = np.clip(-(ax * dx + ay * dy) / (dx * dx + dy * dy), 0, 1)
        u = np.nan_to_num(u)
        return bool(np.min(np.hypot(ax + u * dx, ay + u * dy)) <= BORDER_TOLERANCE_MILES)


class PlaceIndex:
    """Census places and aliases, searchable by name and state."""

    def __init__(self, path, aliases_path=None):
        self._entries = defaultdict(list)
        with open(path, newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                lat, lng = float(row["lat"]), float(row["lng"])
                name = row["name"]
                township = row["kind"] == "cousub"
                rank = TOWNSHIP if township else CDP if name.endswith(" CDP") else PLACE
                for key, prefix in name_keys(name, keep_suffix=township).items():
                    self._entries[(row["state"], key)].append(
                        (PREFIX if prefix else rank, lat, lng)
                    )
        if aliases_path:
            with open(aliases_path, newline="", encoding="utf-8") as fh:
                for row in csv.DictReader(fh):
                    key = (row["state"], normalize_name(row["city"]))
                    self._entries[key].append((ALIAS, float(row["lat"]), float(row["lng"])))
        self._border = Border(Path(path).with_name("us_boundary.json"))

    def find(self, city, state):
        """Coordinates for a city in a state, or None."""
        hit = self._match(city, state)
        return None if hit is SEVERAL else hit

    def _match(self, city, state):
        code = state_code(state)
        if not code:
            return None
        return self._resolve(self._entries.get((code, normalize_name(city)), []))

    def lookup(self, text):
        """Coordinates for free text like 'Chicago, IL' or 'Chicago, Illinois'."""
        text = COUNTRY_SUFFIX.sub("", text.strip()) or text.strip()
        if "," in text:
            city, _, state = text.rpartition(",")
            return self._found(self._match(city, state), text)
        words = text.split()
        for n in (1, 2, 3):
            if len(words) > n and state_code(" ".join(words[-n:])):
                hit = self.find(" ".join(words[:-n]), " ".join(words[-n:]))
                if hit:
                    return hit
        key = normalize_name(text)
        matches, ranks = {}, {}
        for code in STATES:
            entries = [e for e in self._entries.get((code, key), []) if e[0] < TOWNSHIP]
            hit = self._resolve(entries)
            if hit is not None and hit is not SEVERAL:
                matches[code], ranks[code] = hit, min(e[0] for e in entries)
        if len(matches) > 1:
            # A city beats a census-designated place of the same name in another state.
            best = min(ranks.values())
            matches = {c: hit for c, hit in matches.items() if ranks[c] == best}
        if len(matches) > 1:
            raise AmbiguousPlace(text, sorted(matches))
        return self._found(next(iter(matches.values()), None), text)

    def in_usa(self, lat, lng):
        """True if the point is on US land."""
        return self._border.contains(lat, lng)

    @staticmethod
    def _resolve(entries):
        """Best-ranked match. Same-name places far apart are not guessed between."""
        if not entries:
            return None
        top = min(e[0] for e in entries)
        pts = np.array([(lat, lng) for r, lat, lng in entries if r == top])
        if np.ptp(pts[:, 0]) * 69 + np.ptp(pts[:, 1]) * 53 > SAME_PLACE_MILES:
            aliases = [e for e in entries if e[0] == ALIAS]
            return PlaceIndex._resolve(aliases) if aliases and top != ALIAS else SEVERAL
        lat, lng = pts.mean(axis=0)
        return round(float(lat), 6), round(float(lng), 6)

    @staticmethod
    def _found(hit, text):
        if hit is SEVERAL:
            raise LocationError(
                f"There are several places called '{text}'. Use 'lat,lng' to pick one."
            )
        if hit is None:
            raise LocationError(f"Could not find '{text}'. Use 'City, ST' or 'lat,lng'.")
        return hit


PLACE_FILES = ("us_places.csv", "place_aliases.csv")


@cache
def _digest():
    h = hashlib.sha1()
    for name in PLACE_FILES:
        h.update((settings.DATA_DIR / name).read_bytes())
    return h.hexdigest()


def data_digest():
    """Changes whenever the place data does, so station locations get re-imported."""
    return _digest()


@cache
def get_places():
    """The place index, loaded once per process."""
    return PlaceIndex(*(settings.DATA_DIR / name for name in PLACE_FILES))


def parse_location(value):
    """Coordinates from a request value: 'City, ST', 'lat,lng' or {lat, lng}."""
    if isinstance(value, dict):
        lat, lng = value.get("lat"), value.get("lng")
        if not all(isinstance(v, int | float) and not isinstance(v, bool) for v in (lat, lng)):
            raise LocationError("Coordinates need numeric 'lat' and 'lng'.")
    elif isinstance(value, str) and (m := COORDS.match(value)):
        lat, lng = float(m[1]), float(m[2])
    elif isinstance(value, str) and value.strip():
        if len(value) > MAX_INPUT_LENGTH:
            raise LocationError(f"Location names are at most {MAX_INPUT_LENGTH} characters.")
        return get_places().lookup(value)
    else:
        raise LocationError("Location must be 'City, ST', 'lat,lng' or {'lat', 'lng'}.")
    try:
        lat, lng = float(lat), float(lng)
    except OverflowError:
        raise LocationError("Coordinates are out of range.") from None
    if not (-90 <= lat <= 90 and -180 <= lng <= 180) or not get_places().in_usa(lat, lng):
        raise LocationError(f"{lat},{lng} is outside the USA.")
    return lat, lng
