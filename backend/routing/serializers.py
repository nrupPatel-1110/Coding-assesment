from datetime import timedelta

from django.utils import timezone
from rest_framework import serializers

from .services.geocoding import Place
from .services.planner import TripRequest

SAMPLE_INTERVALS = (10, 25, 50)
MAX_LOAD_LB = 80_000  # US federal gross vehicle weight limit
MAX_DEPARTURE_DAYS_AHEAD = 12  # leaves room for the trip and the 48h heatmap inside the 16 day forecast
MAX_DEPARTURE_DAYS_BACK = 1


class LocationField(serializers.Field):
    """Either free text ('Chicago, IL' / '41.88,-87.63') or a picked suggestion {label, lat, lon}."""

    def to_internal_value(self, data):
        if isinstance(data, str):
            text = data.strip()
            if len(text) < 2:
                raise serializers.ValidationError("Enter a location.")
            return text
        if isinstance(data, dict):
            try:
                lat, lon = float(data["lat"]), float(data["lon"])
            except (KeyError, TypeError, ValueError):
                raise serializers.ValidationError("Location needs numeric lat and lon.")
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                raise serializers.ValidationError("Location coordinates are out of range.")
            return Place(label=str(data.get("label") or f"{lat:.4f}, {lon:.4f}"), lat=lat, lon=lon)
        raise serializers.ValidationError("Invalid location.")

    def to_representation(self, value):  # pragma: no cover - input only
        return value


class DepartureField(serializers.DateTimeField):
    """ISO-8601 datetime. A value without an offset is read as UTC."""

    def enforce_timezone(self, value):
        return value if value.tzinfo else timezone.make_aware(value, timezone.utc)


def check_in_forecast_range(value):
    now = timezone.now()
    if value < now - timedelta(days=MAX_DEPARTURE_DAYS_BACK):
        raise serializers.ValidationError("Departure can't be more than a day in the past.")
    if value > now + timedelta(days=MAX_DEPARTURE_DAYS_AHEAD):
        raise serializers.ValidationError(f"Forecasts are only reliable up to {MAX_DEPARTURE_DAYS_AHEAD} days ahead.")
    return value


class AnalyzeRequestSerializer(serializers.Serializer):
    origin = LocationField()
    destination = LocationField()
    departure = DepartureField()
    load_weight_lb = serializers.FloatField(min_value=0, max_value=MAX_LOAD_LB)
    sample_interval_miles = serializers.ChoiceField(choices=SAMPLE_INTERVALS, default=25)

    def validate_sample_interval_miles(self, value):
        return int(value)

    def validate_departure(self, value):
        return check_in_forecast_range(value)

    def to_trip_request(self) -> TripRequest:
        d = self.validated_data
        return TripRequest(
            origin=d["origin"],
            destination=d["destination"],
            departure=d["departure"],
            load_lb=d["load_weight_lb"],
            interval_miles=d["sample_interval_miles"],
        )


class HeatmapRequestSerializer(serializers.Serializer):
    points = serializers.ListField(
        child=serializers.ListField(child=serializers.FloatField(), min_length=2, max_length=2),
        min_length=1,
        max_length=200,
    )
    start = DepartureField()
    load_weight_lb = serializers.FloatField(min_value=0, max_value=MAX_LOAD_LB)

    def validate_start(self, value):
        return check_in_forecast_range(value)

    def validate_points(self, value):
        for lat, lon in value:
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                raise serializers.ValidationError("Point out of range.")
        return [(lat, lon) for lat, lon in value]
