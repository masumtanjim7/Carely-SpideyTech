import uuid

from django.conf import settings
from django.contrib.gis.db import models


class MedicineOrder(models.Model):
    class Status(models.TextChoices):
        PLACED = "placed", "Placed"
        PRESCRIPTION_REVIEW = "prescription_review", "Prescription Review"
        CONFIRMED = "confirmed", "Confirmed"
        PREPARING = "preparing", "Preparing"
        OUT_FOR_DELIVERY = "out_for_delivery", "Out for Delivery"
        DELIVERED = "delivered", "Delivered"
        CANCELLED = "cancelled", "Cancelled"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    family_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="medicine_orders",
    )
    patient = models.ForeignKey(
        "patients.PatientProfile",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="medicine_orders",
    )
    prescription_file = models.FileField(
        upload_to="private/prescriptions/", null=True, blank=True
    )
    medicine_notes = models.TextField(blank=True)
    delivery_address = models.TextField()
    delivery_area = models.CharField(max_length=100)
    delivery_point = models.PointField(
        srid=4326, geography=True, null=True, blank=True
    )
    quoted_amount_bdt = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True
    )
    status = models.CharField(
        max_length=30,
        choices=Status.choices,
        default=Status.PLACED,
    )
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="verified_medicine_orders",
    )
    pharmacy_partner_note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    @property
    def delivery_lat(self):
        return self.delivery_point.y if self.delivery_point else None

    @property
    def delivery_lng(self):
        return self.delivery_point.x if self.delivery_point else None

    def __str__(self):
        return f"MedicineOrder {str(self.id)[:8]} ({self.status})"


class MedicineOrderItem(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.ForeignKey(
        MedicineOrder,
        on_delete=models.CASCADE,
        related_name="items",
    )
    medicine_name = models.CharField(max_length=200)
    quantity = models.PositiveIntegerField(default=1)
    unit_price_bdt = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True
    )

    def __str__(self):
        return f"{self.medicine_name} x{self.quantity}"
