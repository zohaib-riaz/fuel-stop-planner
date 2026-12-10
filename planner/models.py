from django.db import models


class TripPlan(models.Model):
    id = models.CharField(primary_key=True, max_length=40)
    origin = models.CharField(max_length=200)
    destination = models.CharField(max_length=200)
    stop_penalty = models.FloatField()
    body = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.origin} -> {self.destination}"


class StoredRoute(models.Model):
    id = models.CharField(primary_key=True, max_length=40)
    distance_miles = models.FloatField()
    duration_hours = models.FloatField()
    points = models.BinaryField()
    created_at = models.DateTimeField(auto_now_add=True)
