from decimal import Decimal

from rest_framework import serializers

from apps.accounts.serializers import normalize_phone
from apps.bookings.models import Booking
from apps.medicine.models import MedicineOrder
from apps.operations.models import Payment, Review, SupportTicket

PAYMENT_STATUS_CHOICES = Payment.Status.choices
PAYMENT_VERIFY_DECISION_CHOICES = [
    (Payment.Status.VERIFIED, "Verified"),
    (Payment.Status.FAILED, "Failed"),
]
SUPPORT_TICKET_STATUS_CHOICES = SupportTicket.Status.choices


class PaymentSerializer(serializers.ModelSerializer):
    user_email = serializers.EmailField(source="user.email", read_only=True)
    user_name = serializers.CharField(source="user.full_name", read_only=True)

    class Meta:
        model = Payment
        fields = [
            "id",
            "booking",
            "medicine_order",
            "user",
            "user_email",
            "user_name",
            "method",
            "amount_bdt",
            "trx_id",
            "sender_number",
            "status",
            "verified_by",
            "verified_at",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class PaymentCreateSerializer(serializers.Serializer):
    booking = serializers.PrimaryKeyRelatedField(
        queryset=Booking.objects.all(), required=False, allow_null=True
    )
    medicine_order = serializers.PrimaryKeyRelatedField(
        queryset=MedicineOrder.objects.all(), required=False, allow_null=True
    )
    method = serializers.ChoiceField(choices=Payment.Method.choices)
    amount_bdt = serializers.DecimalField(
        max_digits=10, decimal_places=2, min_value=Decimal("0.01")
    )
    trx_id = serializers.CharField(
        max_length=100, required=False, allow_null=True, allow_blank=True
    )
    sender_number = serializers.CharField(
        max_length=20, required=False, allow_blank=True, default=""
    )

    def validate(self, attrs):
        request = self.context["request"]
        booking = attrs.get("booking")
        medicine_order = attrs.get("medicine_order")

        if bool(booking) == bool(medicine_order):
            raise serializers.ValidationError(
                {
                    "non_field_errors": [
                        "Provide exactly one of 'booking' or 'medicine_order'."
                    ]
                }
            )

        if booking and booking.family_user_id != request.user.id:
            raise serializers.ValidationError(
                {"booking": "Selected booking does not belong to your account."}
            )
        if medicine_order and medicine_order.family_user_id != request.user.id:
            raise serializers.ValidationError(
                {"medicine_order": "Selected medicine order does not belong to your account."}
            )

        method = attrs["method"]
        raw_trx = (attrs.get("trx_id") or "").strip().upper()
        raw_sender = (attrs.get("sender_number") or "").strip()

        if method in (Payment.Method.BKASH_MANUAL, Payment.Method.NAGAD_MANUAL):
            errors = {}
            if not raw_trx:
                errors["trx_id"] = ["Transaction ID (trx_id) is required for bKash/Nagad payments."]
            elif Payment.objects.filter(trx_id__iexact=raw_trx).exists():
                errors["trx_id"] = ["This transaction ID (trx_id) has already been submitted."]
            if not raw_sender:
                errors["sender_number"] = ["Sender phone number is required for bKash/Nagad payments."]
            if errors:
                raise serializers.ValidationError(errors)

            attrs["trx_id"] = raw_trx
            attrs["sender_number"] = normalize_phone(raw_sender) or raw_sender
            attrs["initial_status"] = Payment.Status.SUBMITTED
        else:
            if raw_trx:
                if Payment.objects.filter(trx_id__iexact=raw_trx).exists():
                    raise serializers.ValidationError(
                        {"trx_id": ["This transaction ID (trx_id) has already been submitted."]}
                    )
                attrs["trx_id"] = raw_trx
            else:
                attrs["trx_id"] = None
            attrs["sender_number"] = normalize_phone(raw_sender) or ""
            attrs["initial_status"] = Payment.Status.PENDING

        return attrs

    def create(self, validated_data):
        request = self.context["request"]
        initial_status = validated_data.pop("initial_status")
        return Payment.objects.create(
            user=request.user,
            status=initial_status,
            **validated_data,
        )


class PaymentVerifySerializer(serializers.Serializer):
    decision = serializers.ChoiceField(choices=PAYMENT_VERIFY_DECISION_CHOICES)


class ReviewSerializer(serializers.ModelSerializer):
    family_user_name = serializers.CharField(source="family_user.full_name", read_only=True)
    companion_name = serializers.CharField(source="companion.user.full_name", read_only=True)
    companion_average_rating = serializers.DecimalField(
        source="companion.average_rating",
        max_digits=3,
        decimal_places=2,
        read_only=True,
    )

    class Meta:
        model = Review
        fields = [
            "id",
            "booking",
            "family_user",
            "family_user_name",
            "companion",
            "companion_name",
            "companion_average_rating",
            "rating",
            "comment",
            "created_at",
        ]
        read_only_fields = fields


class ReviewCreateSerializer(serializers.Serializer):
    rating = serializers.IntegerField(min_value=1, max_value=5)
    comment = serializers.CharField(required=False, allow_blank=True, default="")


class SupportTicketSerializer(serializers.ModelSerializer):
    user_email = serializers.EmailField(source="user.email", read_only=True)
    user_name = serializers.CharField(source="user.full_name", read_only=True)

    class Meta:
        model = SupportTicket
        fields = [
            "id",
            "user",
            "user_email",
            "user_name",
            "booking",
            "ticket_type",
            "message",
            "status",
            "handled_by",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class SupportTicketCreateSerializer(serializers.Serializer):
    booking = serializers.PrimaryKeyRelatedField(
        queryset=Booking.objects.all(), required=False, allow_null=True
    )
    ticket_type = serializers.ChoiceField(choices=SupportTicket.TicketType.choices)
    message = serializers.CharField()


class SupportTicketUpdateSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=SUPPORT_TICKET_STATUS_CHOICES)
