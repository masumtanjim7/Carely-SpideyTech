from datetime import timedelta

from django.contrib.gis.geos import Point
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.bookings.models import (
    Booking,
    BookingStatusHistory,
    CallSession,
    ServicePackage,
)
from apps.companions.models import CompanionProfile
from apps.patients.models import PatientProfile
from apps.patients.serializers import PatientProfileSerializer


class ServicePackageSerializer(serializers.ModelSerializer):
    class Meta:
        model = ServicePackage
        fields = [
            "id",
            "name",
            "slug",
            "service_type",
            "description",
            "price_bdt",
            "duration_hours",
            "is_active",
        ]
        read_only_fields = fields


class CompanionSummarySerializer(serializers.ModelSerializer):
    user_id = serializers.UUIDField(source="user.id", read_only=True)
    full_name = serializers.CharField(source="user.full_name", read_only=True)
    phone = serializers.CharField(source="user.phone", read_only=True)

    class Meta:
        model = CompanionProfile
        fields = [
            "id",
            "user_id",
            "full_name",
            "phone",
            "gender",
            "is_online",
            "average_rating",
            "total_trips",
            "completion_rate",
        ]
        read_only_fields = fields


class BookingStatusHistorySerializer(serializers.ModelSerializer):
    changed_by_id = serializers.UUIDField(source="changed_by.id", read_only=True, allow_null=True)
    changed_by_name = serializers.SerializerMethodField()

    class Meta:
        model = BookingStatusHistory
        fields = [
            "id",
            "from_status",
            "to_status",
            "changed_by_id",
            "changed_by_name",
            "note",
            "created_at",
        ]
        read_only_fields = fields

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_changed_by_name(self, obj):
        return obj.changed_by.full_name if obj.changed_by else None


class BookingListSerializer(serializers.ModelSerializer):
    patient = PatientProfileSerializer(read_only=True)
    companion = CompanionSummarySerializer(read_only=True)
    package = ServicePackageSerializer(read_only=True)
    pickup_lat = serializers.FloatField(read_only=True)
    pickup_lng = serializers.FloatField(read_only=True)
    destination_lat = serializers.FloatField(read_only=True)
    destination_lng = serializers.FloatField(read_only=True)

    class Meta:
        model = Booking
        fields = [
            "id",
            "family_user",
            "patient",
            "companion",
            "assigned_by",
            "package",
            "pickup_address",
            "pickup_area",
            "pickup_lat",
            "pickup_lng",
            "destination_hospital",
            "destination_lat",
            "destination_lng",
            "scheduled_at",
            "estimated_end_at",
            "gender_preference",
            "preferred_companion",
            "non_clinical_consent_accepted",
            "status",
            "trip_started_at",
            "trip_completed_at",
            "auto_stop_at",
            "notes",
            "cancellation_reason",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class BookingDetailSerializer(BookingListSerializer):
    status_history = BookingStatusHistorySerializer(many=True, read_only=True)

    class Meta(BookingListSerializer.Meta):
        fields = BookingListSerializer.Meta.fields + ["status_history"]
        read_only_fields = fields


class BookingCreateSerializer(serializers.Serializer):
    patient = serializers.PrimaryKeyRelatedField(queryset=PatientProfile.objects.all())
    package = serializers.PrimaryKeyRelatedField(
        queryset=ServicePackage.objects.filter(is_active=True),
        required=False,
        allow_null=True,
    )
    pickup_address = serializers.CharField()
    pickup_area = serializers.CharField(max_length=100)
    pickup_lat = serializers.FloatField(min_value=-90.0, max_value=90.0)
    pickup_lng = serializers.FloatField(min_value=-180.0, max_value=180.0)
    destination_hospital = serializers.CharField(max_length=200)
    destination_lat = serializers.FloatField(
        min_value=-90.0, max_value=90.0, required=False, allow_null=True
    )
    destination_lng = serializers.FloatField(
        min_value=-180.0, max_value=180.0, required=False, allow_null=True
    )
    scheduled_at = serializers.DateTimeField()
    estimated_end_at = serializers.DateTimeField(required=False, allow_null=True)
    gender_preference = serializers.ChoiceField(
        choices=Booking.GenderPreference.choices,
        default=Booking.GenderPreference.ANY,
        required=False,
    )
    preferred_companion = serializers.PrimaryKeyRelatedField(
        queryset=CompanionProfile.objects.filter(
            approval_status=CompanionProfile.ApprovalStatus.APPROVED,
            user__is_active=True,
            user__deleted_at__isnull=True,
        ),
        required=False,
        allow_null=True,
    )
    non_clinical_consent_accepted = serializers.BooleanField()
    notes = serializers.CharField(required=False, allow_blank=True, default="")

    def validate_patient(self, value):
        request = self.context["request"]
        if value.family_user_id != request.user.id:
            raise serializers.ValidationError(
                "Selected patient profile does not belong to your account."
            )
        return value

    def validate_non_clinical_consent_accepted(self, value):
        if value is not True:
            raise serializers.ValidationError(
                "You must accept the non-clinical care consent before booking."
            )
        return value

    def validate(self, attrs):
        dest_lat = attrs.get("destination_lat")
        dest_lng = attrs.get("destination_lng")
        if (dest_lat is None) != (dest_lng is None):
            raise serializers.ValidationError(
                {
                    "destination_location": (
                        "Both destination_lat and destination_lng must be provided together."
                    )
                }
            )

        scheduled_at = attrs["scheduled_at"]
        estimated_end_at = attrs.get("estimated_end_at")
        if estimated_end_at is not None and estimated_end_at <= scheduled_at:
            raise serializers.ValidationError(
                {"estimated_end_at": "estimated_end_at must be later than scheduled_at."}
            )
        return attrs

    def create(self, validated_data):
        request = self.context["request"]
        pickup_lat = validated_data.pop("pickup_lat")
        pickup_lng = validated_data.pop("pickup_lng")
        dest_lat = validated_data.pop("destination_lat", None)
        dest_lng = validated_data.pop("destination_lng", None)

        package = validated_data.get("package")
        scheduled_at = validated_data["scheduled_at"]
        estimated_end_at = validated_data.get("estimated_end_at")
        if estimated_end_at is None:
            duration_hours = package.duration_hours if package else 4
            estimated_end_at = scheduled_at + timedelta(hours=duration_hours)
            validated_data["estimated_end_at"] = estimated_end_at

        pickup_point = Point(float(pickup_lng), float(pickup_lat), srid=4326)
        destination_point = (
            Point(float(dest_lng), float(dest_lat), srid=4326)
            if dest_lat is not None and dest_lng is not None
            else None
        )

        booking = Booking.objects.create(
            family_user=request.user,
            pickup_point=pickup_point,
            destination_point=destination_point,
            status=Booking.Status.REQUESTED,
            **validated_data,
        )
        BookingStatusHistory.objects.create(
            booking=booking,
            from_status="",
            to_status=Booking.Status.REQUESTED,
            changed_by=request.user,
            note="Booking requested by family.",
        )
        return booking


class BookingCancelSerializer(serializers.Serializer):
    cancellation_reason = serializers.CharField(
        required=False, allow_blank=True, default=""
    )


class ScoreBreakdownSerializer(serializers.Serializer):
    distance_score = serializers.FloatField()
    rating_score = serializers.FloatField()
    completion_score = serializers.FloatField()
    preference_bonus = serializers.FloatField()
    area_bonus = serializers.FloatField()
    total_score = serializers.FloatField()


class RankedCandidateSerializer(serializers.Serializer):
    companion_id = serializers.UUIDField()
    full_name = serializers.CharField()
    phone = serializers.CharField(allow_null=True)
    gender = serializers.CharField()
    is_online = serializers.BooleanField()
    distance_km = serializers.FloatField()
    average_rating = serializers.FloatField()
    completion_rate = serializers.FloatField()
    total_trips = serializers.IntegerField()
    has_time_conflict = serializers.BooleanField()
    total_score = serializers.FloatField()
    score_breakdown = ScoreBreakdownSerializer()


class DispatchCandidatesResponseSerializer(serializers.Serializer):
    booking_id = serializers.UUIDField()
    radius_km = serializers.FloatField()
    include_offline = serializers.BooleanField()
    count = serializers.IntegerField()
    candidates = RankedCandidateSerializer(many=True)


class DispatchAssignSerializer(serializers.Serializer):
    companion_id = serializers.UUIDField()
    note = serializers.CharField(required=False, allow_blank=True, default="")


class CompanionRespondSerializer(serializers.Serializer):
    decision = serializers.ChoiceField(choices=[("accept", "Accept"), ("decline", "Decline")])
    note = serializers.CharField(required=False, allow_blank=True, default="")


BOOKING_STATUS_CHOICES = Booking.Status.choices

COMPANION_TRIP_STATUS_CHOICES = [
    (Booking.Status.ON_THE_WAY, "On the Way"),
    (Booking.Status.ARRIVED, "Arrived"),
    (Booking.Status.IN_APPOINTMENT, "In Appointment"),
    (Booking.Status.RETURNING, "Returning"),
    (Booking.Status.COMPLETED, "Completed"),
]


class CompanionTripStatusSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=COMPANION_TRIP_STATUS_CHOICES)
    note = serializers.CharField(required=False, allow_blank=True, default="")


class LiveLocationUpdateSerializer(serializers.Serializer):
    lat = serializers.FloatField(min_value=-90.0, max_value=90.0)
    lng = serializers.FloatField(min_value=-180.0, max_value=180.0)
    heading = serializers.FloatField(required=False, allow_null=True)
    speed = serializers.FloatField(required=False, allow_null=True)


class LiveLocationPointSerializer(serializers.Serializer):
    lat = serializers.FloatField()
    lng = serializers.FloatField()
    heading = serializers.FloatField(allow_null=True)
    speed = serializers.FloatField(allow_null=True)
    updated_at = serializers.DateTimeField()


class LiveLocationPostResponseSerializer(LiveLocationPointSerializer):
    auto_stop_at = serializers.DateTimeField(allow_null=True)


class LocationHistoryPointSerializer(serializers.Serializer):
    lat = serializers.FloatField()
    lng = serializers.FloatField()
    recorded_at = serializers.DateTimeField()


class BookingLocationGetResponseSerializer(serializers.Serializer):
    booking_id = serializers.UUIDField()
    booking_status = serializers.ChoiceField(choices=BOOKING_STATUS_CHOICES)
    auto_stop_at = serializers.DateTimeField(allow_null=True)
    live_location = LiveLocationPointSerializer(allow_null=True)
    history = LocationHistoryPointSerializer(many=True, required=False, allow_null=True)


CALL_STATUS_CHOICES = CallSession.Status.choices
CALL_END_REASON_CHOICES = [
    (CallSession.Status.ENDED, "Ended"),
    (CallSession.Status.REJECTED, "Rejected"),
    (CallSession.Status.MISSED, "Missed"),
    (CallSession.Status.FAILED, "Failed"),
]


class LiveKitTokenPayloadSerializer(serializers.Serializer):
    mode = serializers.ChoiceField(choices=[("live", "Live"), ("mock", "Mock")])
    livekit_url = serializers.CharField(allow_null=True)
    room_name = serializers.CharField()
    token = serializers.CharField(allow_null=True)
    fallback_message = serializers.CharField(allow_blank=True)


class CallSessionSerializer(serializers.ModelSerializer):
    caller_name = serializers.CharField(source="caller.full_name", read_only=True)
    receiver_name = serializers.CharField(source="receiver.full_name", read_only=True)

    class Meta:
        model = CallSession
        fields = [
            "id",
            "booking",
            "caller",
            "caller_name",
            "receiver",
            "receiver_name",
            "room_name",
            "call_type",
            "status",
            "started_at",
            "ended_at",
            "duration_seconds",
        ]
        read_only_fields = fields


class CallInitiateSerializer(serializers.Serializer):
    booking = serializers.UUIDField()
    call_type = serializers.ChoiceField(
        choices=CallSession.CallType.choices,
        default=CallSession.CallType.AUDIO,
        required=False,
    )


class CallSessionWithLiveKitSerializer(serializers.Serializer):
    session = CallSessionSerializer()
    livekit = LiveKitTokenPayloadSerializer()


class CallEndSerializer(serializers.Serializer):
    end_reason = serializers.ChoiceField(
        choices=CALL_END_REASON_CHOICES,
        default=CallSession.Status.ENDED,
        required=False,
    )
