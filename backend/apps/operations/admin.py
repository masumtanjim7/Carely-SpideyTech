from django.contrib import admin, messages
from django.utils import timezone

from apps.operations.models import AuditLog, Payment, Review, SupportTicket


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "user",
        "method",
        "amount_bdt",
        "trx_id",
        "status",
        "verified_by",
        "verified_at",
        "created_at",
    )
    list_filter = ("method", "status", "created_at")
    search_fields = (
        "id",
        "trx_id",
        "sender_number",
        "user__email",
        "user__full_name",
    )
    readonly_fields = ("id", "created_at", "updated_at")
    actions = ("verify_selected_payments",)

    @admin.action(description="Verify selected payments and record audit log")
    def verify_selected_payments(self, request, queryset):
        now = timezone.now()
        verified_count = 0

        for payment in queryset.select_related("user"):
            payment.status = Payment.Status.VERIFIED
            payment.verified_by = request.user
            payment.verified_at = now
            payment.save(
                update_fields=["status", "verified_by", "verified_at", "updated_at"]
            )
            AuditLog.objects.create(
                actor=request.user,
                action="payment_verified",
                target_model="operations.Payment",
                target_id=str(payment.id),
                metadata={
                    "method": payment.method,
                    "trx_id": payment.trx_id,
                    "amount_bdt": str(payment.amount_bdt),
                    "source": "django_admin",
                },
            )
            verified_count += 1

        self.message_user(
            request,
            f"Successfully verified {verified_count} payment(s).",
            level=messages.SUCCESS,
        )


@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    list_display = (
        "booking",
        "family_user",
        "companion",
        "rating",
        "created_at",
    )
    list_filter = ("rating", "created_at")
    search_fields = (
        "booking__id",
        "family_user__email",
        "companion__user__full_name",
        "comment",
    )
    readonly_fields = ("id", "created_at")


@admin.register(SupportTicket)
class SupportTicketAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "ticket_type",
        "user",
        "booking",
        "status",
        "handled_by",
        "created_at",
    )
    list_filter = ("ticket_type", "status", "created_at")
    search_fields = (
        "id",
        "user__email",
        "user__full_name",
        "message",
        "booking__id",
    )
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = (
        "action",
        "actor",
        "target_model",
        "target_id",
        "created_at",
    )
    list_filter = ("action", "target_model", "created_at")
    search_fields = ("action", "target_model", "target_id", "actor__email")
    readonly_fields = ("id", "created_at")
