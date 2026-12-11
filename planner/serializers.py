from django.conf import settings
from rest_framework import serializers


class PenaltyField(serializers.FloatField):
    def to_internal_value(self, data):
        if isinstance(data, bool):
            self.fail("invalid")
        return super().to_internal_value(data)


class PlanRequestSerializer(serializers.Serializer):
    origin = serializers.JSONField()
    destination = serializers.JSONField()
    stop_penalty = PenaltyField(required=False, min_value=0, max_value=100)

    def validate(self, data):
        data.setdefault("stop_penalty", settings.STOP_PENALTY_USD)
        data["stop_penalty"] += 0.0  # -0.0 is the same plan as 0
        return data
