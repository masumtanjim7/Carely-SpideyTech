from django.contrib.auth.models import update_last_login
from django.db import transaction
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.views import TokenRefreshView as BaseTokenRefreshView

from apps.accounts.models import User
from apps.accounts.serializers import (
    AuthResponseSerializer,
    CompanionSubmitResponseSerializer,
    DetailMessageSerializer,
    LoginSerializer,
    OnboardingStatusSerializer,
    PatientSetupResponseSerializer,
    RegisterSerializer,
    SelectRoleSerializer,
    UserMeSerializer,
    UserMeUpdateSerializer,
    compute_next_route,
    get_tokens_for_user,
)
from apps.companions.models import CompanionProfile
from apps.companions.serializers import CompanionProfileSerializer
from apps.operations.models import AuditLog
from apps.patients.models import PatientProfile
from apps.patients.serializers import PatientProfileSerializer


class RegisterView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(
        tags=["Auth"],
        summary="Register a new Carely account",
        request=RegisterSerializer,
        responses={201: AuthResponseSerializer},
    )
    def post(self, request):
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()

        return Response(
            {
                "tokens": get_tokens_for_user(user),
                "user": UserMeSerializer(user).data,
            },
            status=status.HTTP_201_CREATED,
        )


class LoginView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(
        tags=["Auth"],
        summary="Login with email or phone",
        request=LoginSerializer,
        responses={200: AuthResponseSerializer, 401: DetailMessageSerializer},
    )
    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.validated_data.get("user")

        if user is None:
            return Response(
                {"detail": "Invalid credentials or account is inactive."},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        update_last_login(None, user)
        return Response(
            {
                "tokens": get_tokens_for_user(user),
                "user": UserMeSerializer(user).data,
            },
            status=status.HTTP_200_OK,
        )


@extend_schema(tags=["Auth"], summary="Refresh JWT access token")
class CarelyTokenRefreshView(BaseTokenRefreshView):
    permission_classes = [AllowAny]


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Auth"],
        summary="Get current authenticated user profile",
        responses={200: UserMeSerializer},
    )
    def get(self, request):
        return Response(UserMeSerializer(request.user).data, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Auth"],
        summary="Update current user profile",
        request=UserMeUpdateSerializer,
        responses={200: UserMeSerializer},
    )
    def patch(self, request):
        serializer = UserMeUpdateSerializer(
            request.user, data=request.data, partial=True
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(UserMeSerializer(request.user).data, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Auth"],
        summary="Soft-delete current user account",
        responses={200: DetailMessageSerializer},
    )
    @transaction.atomic
    def delete(self, request):
        user = request.user
        user.is_active = False
        user.deleted_at = timezone.now()
        user.save(update_fields=["is_active", "deleted_at", "updated_at"])

        AuditLog.objects.create(
            actor=user,
            action="account_deleted",
            target_model="accounts.User",
            target_id=str(user.id),
            metadata={"email": user.email, "role": user.role},
        )
        return Response(
            {"detail": "Account deleted successfully."},
            status=status.HTTP_200_OK,
        )


class OnboardingStatusView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Onboarding"],
        summary="Get lightweight onboarding status and next route",
        responses={200: OnboardingStatusSerializer},
    )
    def get(self, request):
        user = request.user
        approval_status = None
        rejection_reason = None

        if user.role == User.Role.COMPANION:
            try:
                companion = user.companion_profile
                approval_status = companion.approval_status
                rejection_reason = companion.rejection_reason
            except CompanionProfile.DoesNotExist:
                pass

        return Response(
            {
                "role": user.role,
                "onboarding_step": user.onboarding_step,
                "next_route": compute_next_route(user),
                "approval_status": approval_status,
                "rejection_reason": rejection_reason,
            },
            status=status.HTTP_200_OK,
        )


class SelectRoleView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Onboarding"],
        summary="Select self-service onboarding role (patient_family or companion)",
        request=SelectRoleSerializer,
        responses={200: UserMeSerializer},
    )
    @transaction.atomic
    def post(self, request):
        serializer = SelectRoleSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        role = serializer.validated_data["role"]

        user = request.user
        user.role = role
        user.onboarding_step = User.OnboardingStep.ROLE_SELECTED
        user.save(update_fields=["role", "onboarding_step", "updated_at"])

        if role == User.Role.COMPANION:
            CompanionProfile.objects.get_or_create(user=user)

        return Response(UserMeSerializer(user).data, status=status.HTTP_200_OK)


class PatientSetupView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Onboarding"],
        summary="Complete initial patient setup during onboarding",
        request=PatientProfileSerializer,
        responses={201: PatientSetupResponseSerializer, 403: DetailMessageSerializer},
    )
    @transaction.atomic
    def post(self, request):
        user = request.user
        if user.role != User.Role.PATIENT_FAMILY:
            return Response(
                {"detail": "Only users with the 'patient_family' role can complete patient setup."},
                status=status.HTTP_403_FORBIDDEN,
            )

        serializer = PatientProfileSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        PatientProfile.objects.filter(family_user=user, is_default=True).update(
            is_default=False
        )
        patient = serializer.save(family_user=user, is_default=True)

        user.onboarding_step = User.OnboardingStep.COMPLETED
        user.save(update_fields=["onboarding_step", "updated_at"])

        return Response(
            {
                "user": UserMeSerializer(user).data,
                "patient": PatientProfileSerializer(patient).data,
            },
            status=status.HTTP_201_CREATED,
        )


class CompanionSetupView(APIView):
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def _get_companion_profile(self, user):
        profile, _ = CompanionProfile.objects.get_or_create(user=user)
        return profile

    @extend_schema(
        tags=["Onboarding"],
        summary="Get companion onboarding profile draft",
        responses={200: CompanionProfileSerializer, 403: DetailMessageSerializer},
    )
    def get(self, request):
        if request.user.role != User.Role.COMPANION:
            return Response(
                {"detail": "Only users with the 'companion' role can access companion setup."},
                status=status.HTTP_403_FORBIDDEN,
            )
        profile = self._get_companion_profile(request.user)
        return Response(
            CompanionProfileSerializer(profile, context={"request": request}).data,
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        tags=["Onboarding"],
        summary="Progressively save companion onboarding details and documents",
        request=CompanionProfileSerializer,
        responses={200: CompanionProfileSerializer, 403: DetailMessageSerializer},
    )
    def patch(self, request):
        if request.user.role != User.Role.COMPANION:
            return Response(
                {"detail": "Only users with the 'companion' role can update companion setup."},
                status=status.HTTP_403_FORBIDDEN,
            )
        profile = self._get_companion_profile(request.user)
        serializer = CompanionProfileSerializer(
            profile,
            data=request.data,
            partial=True,
            context={"request": request},
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data, status=status.HTTP_200_OK)


class CompanionSubmitView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Onboarding"],
        summary="Submit or resubmit companion profile for operations approval",
        request=None,
        responses={200: CompanionSubmitResponseSerializer, 403: DetailMessageSerializer},
    )
    @transaction.atomic
    def post(self, request):
        user = request.user
        if user.role != User.Role.COMPANION:
            return Response(
                {"detail": "Only users with the 'companion' role can submit companion verification."},
                status=status.HTTP_403_FORBIDDEN,
            )

        profile, _ = CompanionProfile.objects.get_or_create(user=user)
        errors = {}

        required_text_fields = [
            "nid_number",
            "gender",
            "permanent_address",
            "emergency_contact_name",
            "emergency_contact_phone",
        ]
        for field_name in required_text_fields:
            value = getattr(profile, field_name)
            if not value or not str(value).strip():
                errors[field_name] = ["This field is required before submission."]

        if not profile.date_of_birth:
            errors["date_of_birth"] = ["This field is required before submission."]

        for file_field in ("nid_front_file", "nid_back_file", "photo_file"):
            if not getattr(profile, file_field):
                errors[file_field] = ["This document upload is required before submission."]

        if not isinstance(profile.available_days, list) or len(profile.available_days) == 0:
            errors["available_days"] = ["Please select at least one available day."]

        if not isinstance(profile.accessible_areas, list) or len(profile.accessible_areas) == 0:
            errors["accessible_areas"] = ["Please select at least one accessible area."]

        if errors:
            return Response(errors, status=status.HTTP_400_BAD_REQUEST)

        was_rejected = (
            profile.approval_status == CompanionProfile.ApprovalStatus.REJECTED
            or user.onboarding_step == User.OnboardingStep.REJECTED
        )

        profile.approval_status = CompanionProfile.ApprovalStatus.PENDING
        profile.rejection_reason = ""
        profile.save(update_fields=["approval_status", "rejection_reason", "updated_at"])

        user.onboarding_step = User.OnboardingStep.PENDING_APPROVAL
        user.save(update_fields=["onboarding_step", "updated_at"])

        AuditLog.objects.create(
            actor=user,
            action="companion_submitted_for_approval",
            target_model="companions.CompanionProfile",
            target_id=str(profile.id),
            metadata={
                "email": user.email,
                "resubmission": was_rejected,
            },
        )

        return Response(
            {
                "user": UserMeSerializer(user).data,
                "companion": CompanionProfileSerializer(
                    profile, context={"request": request}
                ).data,
            },
            status=status.HTTP_200_OK,
        )
