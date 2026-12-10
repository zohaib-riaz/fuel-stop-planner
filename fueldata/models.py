from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from django.db import models


class Station(models.Model):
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
    version = models.CharField(max_length=40)
    loaded_at = models.DateTimeField(auto_now_add=True)
    station_count = models.IntegerField()
    matched_count = models.IntegerField()


def current_version():
    snap = PriceSnapshot.objects.order_by("-loaded_at", "-id").first()
    return snap.version if snap else "empty"


@dataclass(frozen=True)
class StationArrays:
    ids: np.ndarray
    names: list
    cities: list
    states: list
    prices: np.ndarray
    lat: np.ndarray
    lng: np.ndarray


def load_station_arrays(version=None):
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
