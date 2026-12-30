import uuid
from decimal import Decimal

from django.conf import settings
from django.contrib.gis.db import models


class CompanionProfile(models.Model):
    class Gender(models.TextChoices):
        MALE = "male", "Male"
        FEMALE = "female", "Female"
        OTHER = "other", "Other"

    class ApprovalStatus(models.TextChoices):
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="companion_profile",
    )

    # Legal information
    nid_number = models.CharField(max_length=50, blank=True)
    date_of_birth = models.DateField(null=True, blank=True)
    gender = models.CharField(max_length=10, choices=Gender.choices, blank=True)
    permanent_address = models.TextField(blank=True)
    emergency_contact_name = models.CharField(max_length=150, blank=True)
    emergency_contact_phone = models.CharField(max_length=20, blank=True)

    # Legal documents (nullable/blankable for progressive wizard save)
    nid_front_file = models.FileField(
        upload_to="private/companions/", null=True, blank=True
    )
    nid_back_file = models.FileField(
        upload_to="private/companions/", null=True, blank=True
    )
    photo_file = models.ImageField(
        upload_to="private/companions/", null=True, blank=True
    )
    verification_doc_file = models.FileField(
        upload_to="private/companions/", null=True, blank=True
    )

    # Availability & coverage areas
    available_days = models.JSONField(default=list, blank=True)
    available_time_start = models.TimeField(null=True, blank=True)
    available_time_end = models.TimeField(null=True, blank=True)
    accessible_areas = models.JSONField(default=list, blank=True)

    # Geospatial fields
    base_location = models.PointField(
        srid=4326, geography=True, null=True, blank=True, spatial_index=True
    )
    last_known_location = models.PointField(
        srid=4326, geography=True, null=True, blank=True, spatial_index=True
    )
    is_online = models.BooleanField(default=False)

    # Approval workflow
    approval_status = models.CharField(
        max_length=20,
        choices=ApprovalStatus.choices,
        default=ApprovalStatus.PENDING,
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="approved_companions",
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.TextField(blank=True)

    # Ranking metrics
    average_rating = models.DecimalField(
        max_digits=3, decimal_places=2, default=Decimal("5.00")
    )
    total_trips = models.PositiveIntegerField(default=0)
    completion_rate = models.DecimalField(
        max_digits=5, decimal_places=2, default=Decimal("100.00")
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    @property
    def base_lat(self):
        return self.base_location.y if self.base_location else None

    @property
    def base_lng(self):
        return self.base_location.x if self.base_location else None

    def __str__(self):
        return f"{self.user.full_name} ({self.get_approval_status_display()})"
