from django.contrib.gis.geos import Point
from rest_framework import serializers

from apps.companions.models import CompanionProfile


class CompanionProfileSerializer(serializers.ModelSerializer):
    base_lat = serializers.FloatField(required=False, allow_null=True)
    base_lng = serializers.FloatField(required=False, allow_null=True)

    class Meta:
        model = CompanionProfile
        fields = [
            "id",
            "nid_number",
            "date_of_birth",
            "gender",
            "permanent_address",
            "emergency_contact_name",
            "emergency_contact_phone",
            "nid_front_file",
            "nid_back_file",
            "photo_file",
            "verification_doc_file",
            "available_days",
            "available_time_start",
            "available_time_end",
            "accessible_areas",
            "base_lat",
            "base_lng",
            "is_online",
            "approval_status",
            "approved_at",
            "rejection_reason",
            "average_rating",
            "total_trips",
            "completion_rate",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "approval_status",
            "approved_at",
            "rejection_reason",
            "average_rating",
            "total_trips",
            "completion_rate",
            "created_at",
            "updated_at",
        ]

    def validate_available_days(self, value):
        if not isinstance(value, list) or not all(
            isinstance(item, str) and item.strip() for item in value
        ):
            raise serializers.ValidationError(
                "available_days must be a list of non-empty day strings."
            )
        return [item.strip().lower() for item in value]

    def validate_accessible_areas(self, value):
        if not isinstance(value, list) or not all(
            isinstance(item, str) and item.strip() for item in value
        ):
            raise serializers.ValidationError(
                "accessible_areas must be a list of non-empty area names."
            )
        return [item.strip() for item in value]

    def validate(self, attrs):
        has_lat = "base_lat" in attrs
        has_lng = "base_lng" in attrs
        if has_lat != has_lng:
            raise serializers.ValidationError(
                {"base_location": "Both base_lat and base_lng must be provided together."}
            )
        if has_lat and has_lng:
            lat = attrs["base_lat"]
            lng = attrs["base_lng"]
            if (lat is None) != (lng is None):
                raise serializers.ValidationError(
                    {"base_location": "Both base_lat and base_lng must be non-null or both null."}
                )
            if lat is not None and not (-90.0 <= lat <= 90.0):
                raise serializers.ValidationError(
                    {"base_lat": "Latitude must be between -90 and 90."}
                )
            if lng is not None and not (-180.0 <= lng <= 180.0):
                raise serializers.ValidationError(
                    {"base_lng": "Longitude must be between -180 and 180."}
                )
        return attrs

    def update(self, instance, validated_data):
        has_coords = "base_lat" in validated_data and "base_lng" in validated_data
        base_lat = validated_data.pop("base_lat", None)
        base_lng = validated_data.pop("base_lng", None)

        if has_coords:
            if base_lat is not None and base_lng is not None:
                instance.base_location = Point(float(base_lng), float(base_lat), srid=4326)
            else:
                instance.base_location = None

        return super().update(instance, validated_data)


class CompanionAvailabilitySerializer(serializers.Serializer):
    is_online = serializers.BooleanField(required=False)
    lat = serializers.FloatField(
        min_value=-90.0, max_value=90.0, required=False, allow_null=True
    )
    lng = serializers.FloatField(
        min_value=-180.0, max_value=180.0, required=False, allow_null=True
    )
    updated_at = serializers.DateTimeField(read_only=True)

    def validate(self, attrs):
        has_lat = "lat" in attrs
        has_lng = "lng" in attrs
        if has_lat != has_lng:
            raise serializers.ValidationError(
                {"location": "Both lat and lng must be provided together."}
            )
        if has_lat and has_lng and (attrs["lat"] is None) != (attrs["lng"] is None):
            raise serializers.ValidationError(
                {"location": "Both lat and lng must be non-null or both null."}
            )
        return attrs

