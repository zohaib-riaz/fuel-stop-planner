from django.conf import settings
from rest_framework import serializers


class PlanRequestSerializer(serializers.Serializer):
    origin = serializers.JSONField()
    destination = serializers.JSONField()
    stop_penalty = serializers.FloatField(required=False, min_value=0, max_value=100)

    def validate(self, data):
        data.setdefault("stop_penalty", settings.STOP_PENALTY_USD)
        return data
