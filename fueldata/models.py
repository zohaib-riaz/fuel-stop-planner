"""Fuel stations from the CSV, and a fast in-memory copy of them for planning."""

from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from django.db import models


class Station(models.Model):
    """One truck stop from the CSV, with its lowest price and location."""

    opis_id = models.IntegerField(unique=True)
    name = models.CharField(max_length=200)
    address = models.CharField(max_length=300)
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=2)
    price = models.DecimalField(max_digits=12, decimal_places=8)
    lat = models.FloatField(null=True)
    lng = models.FloatField(null=True)

    def __str__(self):
        return f"{self.name} ({self.city}, {self.state})"


class PriceSnapshot(models.Model):
    """One CSV import: when, how many stations, and a hash of the files."""

    version = models.CharField(max_length=40)
    loaded_at = models.DateTimeField(auto_now_add=True)
    station_count = models.IntegerField()
    matched_count = models.IntegerField()


def current_version():
    """Hash of the latest import; it changes when prices change."""
    snap = PriceSnapshot.objects.order_by("-loaded_at", "-id").first()
    return snap.version if snap else "empty"


@dataclass(frozen=True)
class StationArrays:
    """All located stations as numpy arrays for fast searching."""

    ids: np.ndarray
    names: list
    cities: list
    states: list
    prices: np.ndarray
    lat: np.ndarray
    lng: np.ndarray


def load_station_arrays(version=None):
    """Station arrays for the current import, loaded once."""
    return _arrays_for(version or current_version())


@lru_cache(maxsize=2)
def _arrays_for(version):
    rows = list(
        Station.objects.filter(lat__isnull=False)
        .order_by("opis_id")
        .values_list("opis_id", "name", "city", "state", "price", "lat", "lng")
    )
    cols = list(zip(*rows, strict=True)) if rows else [()] * 7
    return StationArrays(
        ids=np.array(cols[0], dtype=int),
        names=list(cols[1]),
        cities=list(cols[2]),
        states=list(cols[3]),
        prices=np.array(cols[4], dtype=float),
        lat=np.array(cols[5], dtype=float),
        lng=np.array(cols[6], dtype=float),
    )
