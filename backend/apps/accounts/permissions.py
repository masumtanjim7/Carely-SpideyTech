from rest_framework.permissions import BasePermission

from apps.accounts.models import User
from apps.companions.models import CompanionProfile


class IsPatientFamily(BasePermission):
    message = "Only onboarded Patient/Family accounts can access this endpoint."

    def has_permission(self, request, view):
        user = request.user
        return bool(
            user
            and user.is_authenticated
            and user.role == User.Role.PATIENT_FAMILY
            and user.onboarding_step == User.OnboardingStep.COMPLETED
        )


class IsApprovedCompanion(BasePermission):
    message = "Only approved and onboarded Carely Companions can access this endpoint."

    def has_permission(self, request, view):
        user = request.user
        if not (
            user
            and user.is_authenticated
            and user.role == User.Role.COMPANION
            and user.onboarding_step == User.OnboardingStep.COMPLETED
        ):
            return False

        try:
            profile = user.companion_profile
        except CompanionProfile.DoesNotExist:
            return False

        return profile.approval_status == CompanionProfile.ApprovalStatus.APPROVED


class IsManagerOrSuperAdmin(BasePermission):
    message = "Only Carely Operations Managers or Super Admins can access this endpoint."

    def has_permission(self, request, view):
        user = request.user
        return bool(
            user
            and user.is_authenticated
            and user.role in (User.Role.MANAGER, User.Role.SUPER_ADMIN)
        )
