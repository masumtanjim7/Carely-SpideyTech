from django.conf import settings
from django.contrib import admin, messages
from django.contrib.gis.admin import GISModelAdmin
from django.core.mail import send_mail
from django.utils import timezone

from apps.accounts.models import User
from apps.companions.models import CompanionProfile
from apps.operations.models import AuditLog


@admin.register(CompanionProfile)
class CompanionProfileAdmin(GISModelAdmin):
    list_display = (
        "user",
        "gender",
        "approval_status",
        "is_online",
        "average_rating",
        "total_trips",
        "completion_rate",
        "approved_by",
        "approved_at",
    )
    list_filter = ("approval_status", "is_online", "gender", "created_at")
    search_fields = (
        "user__email",
        "user__full_name",
        "user__phone",
        "nid_number",
        "emergency_contact_name",
        "emergency_contact_phone",
    )
    readonly_fields = ("id", "created_at", "updated_at")
    actions = ("approve_selected_companions", "reject_selected_companions")

    @admin.action(description="Approve selected companions and notify via email")
    def approve_selected_companions(self, request, queryset):
        now = timezone.now()
        approved_count = 0

        for companion in queryset.select_related("user"):
            companion.approval_status = CompanionProfile.ApprovalStatus.APPROVED
            companion.approved_by = request.user
            companion.approved_at = now
            companion.rejection_reason = ""
            companion.save(
                update_fields=[
                    "approval_status",
                    "approved_by",
                    "approved_at",
                    "rejection_reason",
                    "updated_at",
                ]
            )

            companion.user.onboarding_step = User.OnboardingStep.COMPLETED
            companion.user.save(update_fields=["onboarding_step", "updated_at"])

            AuditLog.objects.create(
                actor=request.user,
                action="companion_approved",
                target_model="companions.CompanionProfile",
                target_id=str(companion.id),
                metadata={
                    "companion_user_id": str(companion.user_id),
                    "companion_email": companion.user.email,
                },
            )

            send_mail(
                subject="Carely — Your Companion Application Has Been Approved!",
                message=(
                    f"Hello {companion.user.full_name},\n\n"
                    "Congratulations! Your Carely Companion profile has been verified and approved. "
                    "You can now sign in to Carely and start accepting companion trips.\n\n"
                    "Carely — Healthcare, made easier."
                ),
                from_email=getattr(settings, "DEFAULT_FROM_EMAIL", "noreply@carely.local"),
                recipient_list=[companion.user.email],
                fail_silently=False,
            )
            approved_count += 1

        self.message_user(
            request,
            f"Successfully approved {approved_count} companion(s) and sent approval email(s).",
            level=messages.SUCCESS,
        )

    @admin.action(description="Reject selected companions")
    def reject_selected_companions(self, request, queryset):
        rejected_count = 0

        for companion in queryset.select_related("user"):
            companion.approval_status = CompanionProfile.ApprovalStatus.REJECTED
            companion.save(update_fields=["approval_status", "updated_at"])

            companion.user.onboarding_step = User.OnboardingStep.REJECTED
            companion.user.save(update_fields=["onboarding_step", "updated_at"])

            AuditLog.objects.create(
                actor=request.user,
                action="companion_rejected",
                target_model="companions.CompanionProfile",
                target_id=str(companion.id),
                metadata={
                    "companion_user_id": str(companion.user_id),
                    "companion_email": companion.user.email,
                    "rejection_reason": companion.rejection_reason,
                },
            )
            rejected_count += 1

        self.message_user(
            request,
            f"Rejected {rejected_count} companion(s) and logged audit trail.",
            level=messages.WARNING,
        )
