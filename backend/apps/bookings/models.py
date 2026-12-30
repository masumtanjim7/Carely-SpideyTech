import uuid

from django.conf import settings
from django.contrib.gis.db import models


class ServicePackage(models.Model):
    class ServiceType(models.TextChoices):
        MEDICAL_COMPANION = "medical_companion", "Medical Companion"
        MEDICINE_SUPPORT = "medicine_support", "Medicine Support"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=150)
    slug = models.SlugField(max_length=160, unique=True)
    service_type = models.CharField(max_length=30, choices=ServiceType.choices)
    description = models.TextField(blank=True)
    price_bdt = models.DecimalField(max_digits=10, decimal_places=2)
    duration_hours = models.PositiveSmallIntegerField(default=4)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["price_bdt", "name"]

    def __str__(self):
        return f"{self.name} ({self.price_bdt} BDT)"


class Booking(models.Model):
    class GenderPreference(models.TextChoices):
        ANY = "any", "Any"
        MALE = "male", "Male"
        FEMALE = "female", "Female"

    class Status(models.TextChoices):
        REQUESTED = "requested", "Requested"
        CONFIRMED = "confirmed", "Confirmed"
        COMPANION_ASSIGNED = "companion_assigned", "Companion Assigned"
        ON_THE_WAY = "on_the_way", "On the Way"
        ARRIVED = "arrived", "Arrived"
        IN_APPOINTMENT = "in_appointment", "In Appointment"
        RETURNING = "returning", "Returning"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"
        NO_SHOW = "no_show", "No Show"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    family_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="bookings",
    )
    patient = models.ForeignKey(
        "patients.PatientProfile",
        on_delete=models.PROTECT,
        related_name="bookings",
    )
    companion = models.ForeignKey(
        "companions.CompanionProfile",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="bookings",
    )
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assigned_bookings",
    )
    package = models.ForeignKey(
        ServicePackage,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="bookings",
    )

    # Locations
    pickup_address = models.TextField()
    pickup_area = models.CharField(max_length=100)
    pickup_point = models.PointField(srid=4326, geography=True, spatial_index=True)
    destination_hospital = models.CharField(max_length=200)
    destination_point = models.PointField(
        srid=4326, geography=True, null=True, blank=True
    )

    # Schedule & preferences
    scheduled_at = models.DateTimeField()
    estimated_end_at = models.DateTimeField(null=True, blank=True)
    gender_preference = models.CharField(
        max_length=10,
        choices=GenderPreference.choices,
        default=GenderPreference.ANY,
    )
    preferred_companion = models.ForeignKey(
        "companions.CompanionProfile",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="preferred_in_bookings",
    )
    non_clinical_consent_accepted = models.BooleanField(default=False)

    # Lifecycle
    status = models.CharField(
        max_length=30,
        choices=Status.choices,
        default=Status.REQUESTED,
    )
    trip_started_at = models.DateTimeField(null=True, blank=True)
    trip_completed_at = models.DateTimeField(null=True, blank=True)
    auto_stop_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)
    cancellation_reason = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-scheduled_at", "-created_at"]

    @property
    def pickup_lat(self):
        return self.pickup_point.y if self.pickup_point else None

    @property
    def pickup_lng(self):
        return self.pickup_point.x if self.pickup_point else None

    @property
    def destination_lat(self):
        return self.destination_point.y if self.destination_point else None

    @property
    def destination_lng(self):
        return self.destination_point.x if self.destination_point else None

    def __str__(self):
        return f"Booking {str(self.id)[:8]} — {self.patient.full_name} ({self.status})"


class BookingStatusHistory(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    booking = models.ForeignKey(
        Booking,
        on_delete=models.CASCADE,
        related_name="status_history",
    )
    from_status = models.CharField(
        max_length=30, choices=Booking.Status.choices, blank=True
    )
    to_status = models.CharField(max_length=30, choices=Booking.Status.choices)
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="booking_status_changes",
    )
    note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name_plural = "Booking status histories"

    def __str__(self):
        return f"{str(self.booking_id)[:8]}: {self.from_status} -> {self.to_status}"


class LiveLocation(models.Model):
    booking = models.OneToOneField(
        Booking,
        on_delete=models.CASCADE,
        primary_key=True,
        related_name="live_location",
    )
    point = models.PointField(srid=4326, geography=True)
    heading = models.FloatField(null=True, blank=True)
    speed = models.FloatField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]

    def __str__(self):
        return f"LiveLocation for Booking {str(self.booking_id)[:8]}"


class LocationHistory(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    booking = models.ForeignKey(
        Booking,
        on_delete=models.CASCADE,
        related_name="location_history",
    )
    point = models.PointField(srid=4326, geography=True)
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-recorded_at"]
        verbose_name_plural = "Location histories"

    def __str__(self):
        return f"LocationHistory for Booking {str(self.booking_id)[:8]} @ {self.recorded_at}"


class CallSession(models.Model):
    class CallType(models.TextChoices):
        AUDIO = "audio", "Audio"
        VIDEO = "video", "Video"

    class Status(models.TextChoices):
        RINGING = "ringing", "Ringing"
        ANSWERED = "answered", "Answered"
        ENDED = "ended", "Ended"
        MISSED = "missed", "Missed"
        REJECTED = "rejected", "Rejected"
        FAILED = "failed", "Failed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    booking = models.ForeignKey(
        Booking,
        on_delete=models.CASCADE,
        related_name="call_sessions",
    )
    caller = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="outgoing_calls",
    )
    receiver = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="incoming_calls",
    )
    room_name = models.CharField(max_length=120, unique=True)
    call_type = models.CharField(
        max_length=10,
        choices=CallType.choices,
        default=CallType.AUDIO,
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.RINGING,
    )
    started_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    duration_seconds = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-started_at"]

    def __str__(self):
        return f"{self.call_type.title()} Call ({self.room_name}) — {self.status}"
