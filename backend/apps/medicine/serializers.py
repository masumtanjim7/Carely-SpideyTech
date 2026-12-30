import json

from django.contrib.gis.geos import Point
from rest_framework import serializers

from apps.medicine.models import MedicineOrder, MedicineOrderItem
from apps.patients.models import PatientProfile

MEDICINE_ORDER_STATUS_CHOICES = MedicineOrder.Status.choices


class MedicineOrderItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = MedicineOrderItem
        fields = ["id", "medicine_name", "quantity", "unit_price_bdt"]
        read_only_fields = ["id"]


class MedicineOrderItemInputSerializer(serializers.Serializer):
    medicine_name = serializers.CharField(max_length=200)
    quantity = serializers.IntegerField(min_value=1, default=1)


class MedicineOrderSerializer(serializers.ModelSerializer):
    items = MedicineOrderItemSerializer(many=True, read_only=True)
    delivery_lat = serializers.FloatField(read_only=True)
    delivery_lng = serializers.FloatField(read_only=True)

    class Meta:
        model = MedicineOrder
        fields = [
            "id",
            "family_user",
            "patient",
            "prescription_file",
            "medicine_notes",
            "delivery_address",
            "delivery_area",
            "delivery_lat",
            "delivery_lng",
            "quoted_amount_bdt",
            "status",
            "verified_by",
            "pharmacy_partner_note",
            "items",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class MedicineOrderCreateSerializer(serializers.Serializer):
    patient = serializers.PrimaryKeyRelatedField(
        queryset=PatientProfile.objects.all(), required=False, allow_null=True
    )
    prescription_file = serializers.FileField(required=False, allow_null=True)
    medicine_notes = serializers.CharField(required=False, allow_blank=True, default="")
    delivery_address = serializers.CharField()
    delivery_area = serializers.CharField(max_length=100)
    delivery_lat = serializers.FloatField(
        min_value=-90.0, max_value=90.0, required=False, allow_null=True
    )
    delivery_lng = serializers.FloatField(
        min_value=-180.0, max_value=180.0, required=False, allow_null=True
    )
    items = MedicineOrderItemInputSerializer(many=True, required=False)

    def to_internal_value(self, data):
        # Support JSON-encoded 'items' list when submitted via multipart/form-data
        raw_items = data.get("items") if hasattr(data, "get") else None
        if isinstance(raw_items, str):
            mutable = data.dict() if hasattr(data, "dict") else dict(data)
            try:
                parsed = json.loads(raw_items) if raw_items.strip() else []
            except json.JSONDecodeError as exc:
                raise serializers.ValidationError(
                    {"items": "Invalid JSON format for items."}
                ) from exc
            mutable["items"] = parsed
            data = mutable
        return super().to_internal_value(data)

    def validate_patient(self, value):
        if value is None:
            return None
        request = self.context["request"]
        if value.family_user_id != request.user.id:
            raise serializers.ValidationError(
                "Selected patient profile does not belong to your account."
            )
        return value

    def validate(self, attrs):
        lat = attrs.get("delivery_lat")
        lng = attrs.get("delivery_lng")
        if (lat is None) != (lng is None):
            raise serializers.ValidationError(
                {
                    "delivery_location": (
                        "Both delivery_lat and delivery_lng must be provided together."
                    )
                }
            )

        has_prescription = bool(attrs.get("prescription_file"))
        has_notes = bool((attrs.get("medicine_notes") or "").strip())
        has_items = bool(attrs.get("items"))

        if not (has_prescription or has_notes or has_items):
            raise serializers.ValidationError(
                {
                    "non_field_errors": [
                        "Provide at least one of prescription_file, medicine_notes, or items."
                    ]
                }
            )
        return attrs

    def create(self, validated_data):
        request = self.context["request"]
        items_data = validated_data.pop("items", [])
        lat = validated_data.pop("delivery_lat", None)
        lng = validated_data.pop("delivery_lng", None)

        delivery_point = (
            Point(float(lng), float(lat), srid=4326)
            if lat is not None and lng is not None
            else None
        )
        initial_status = (
            MedicineOrder.Status.PRESCRIPTION_REVIEW
            if validated_data.get("prescription_file")
            else MedicineOrder.Status.PLACED
        )

        order = MedicineOrder.objects.create(
            family_user=request.user,
            delivery_point=delivery_point,
            status=initial_status,
            **validated_data,
        )

        if items_data:
            MedicineOrderItem.objects.bulk_create(
                [
                    MedicineOrderItem(
                        order=order,
                        medicine_name=item["medicine_name"],
                        quantity=item.get("quantity", 1),
                    )
                    for item in items_data
                ]
            )
        return order


class MedicineOrderItemQuoteSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    unit_price_bdt = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=0)


class MedicineOrderQuoteSerializer(serializers.Serializer):
    quoted_amount_bdt = serializers.DecimalField(
        max_digits=10, decimal_places=2, min_value=0, required=False, allow_null=True
    )
    pharmacy_partner_note = serializers.CharField(required=False, allow_blank=True)
    status = serializers.ChoiceField(
        choices=MEDICINE_ORDER_STATUS_CHOICES, required=False
    )
    items = MedicineOrderItemQuoteSerializer(many=True, required=False)
