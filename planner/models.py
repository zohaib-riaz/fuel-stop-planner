"""Saved plans and saved routes, so repeat requests skip the work."""

from django.db import models


class TripPlan(models.Model):
    """A finished plan, stored by its id."""

    id = models.CharField(primary_key=True, max_length=40)
    origin = models.CharField(max_length=200)
    destination = models.CharField(max_length=200)
    stop_penalty = models.FloatField()
    body = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.origin} -> {self.destination}"


class StoredRoute(models.Model):
    """An OSRM route, stored by start and finish so it's only fetched once."""

    id = models.CharField(primary_key=True, max_length=40)
    distance_miles = models.FloatField()
    duration_hours = models.FloatField()
    points = models.BinaryField()
    created_at = models.DateTimeField(auto_now_add=True)
