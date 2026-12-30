import re

from django.db.models import Q
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts.models import User
from apps.companions.models import CompanionProfile
from apps.companions.serializers import CompanionProfileSerializer
from apps.patients.serializers import PatientProfileSerializer


def normalize_phone(phone: str | None) -> str | None:
    if phone is None:
        return None
    cleaned = phone.strip()
    if not cleaned:
        return None
    has_plus = cleaned.startswith("+")
    digits = re.sub(r"[^\d]", "", cleaned)
    if not digits:
        return None
    return f"+{digits}" if has_plus else digits


def compute_next_route(user: User) -> str:
    if user.onboarding_step == User.OnboardingStep.COMPLETED or user.role in (
        User.Role.MANAGER,
        User.Role.SUPER_ADMIN,
    ):
        return "home"
    if user.onboarding_step == User.OnboardingStep.PENDING_APPROVAL:
        return "pending_approval"
    if user.onboarding_step == User.OnboardingStep.REJECTED:
        return "rejected"
    if (
        user.role == User.Role.UNASSIGNED
        or user.onboarding_step == User.OnboardingStep.REGISTERED
    ):
        return "role_selection"
    if user.role == User.Role.PATIENT_FAMILY:
        return "patient_setup"
    if user.role == User.Role.COMPANION:
        return "companion_setup"
    return "role_selection"


def get_tokens_for_user(user: User) -> dict:
    refresh = RefreshToken.for_user(user)
    return {
        "access": str(refresh.access_token),
        "refresh": str(refresh),
    }


class TokenPairSerializer(serializers.Serializer):
    access = serializers.CharField()
    refresh = serializers.CharField()


class CompanionStatusSerializer(serializers.Serializer):
    approval_status = serializers.CharField()
    rejection_reason = serializers.CharField()
    is_online = serializers.BooleanField()


class UserMeSerializer(serializers.ModelSerializer):
    next_route = serializers.SerializerMethodField()
    companion_status = serializers.SerializerMethodField()
    patients_count = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            "id",
            "email",
            "phone",
            "full_name",
            "role",
            "onboarding_step",
            "preferred_language",
            "fcm_token",
            "next_route",
            "companion_status",
            "patients_count",
        ]
        read_only_fields = fields

    @extend_schema_field(serializers.CharField())
    def get_next_route(self, obj: User) -> str:
        return compute_next_route(obj)

    @extend_schema_field(CompanionStatusSerializer(allow_null=True))
    def get_companion_status(self, obj: User):
        if obj.role != User.Role.COMPANION:
            return None
        try:
            profile = obj.companion_profile
        except CompanionProfile.DoesNotExist:
            return None
        return {
            "approval_status": profile.approval_status,
            "rejection_reason": profile.rejection_reason,
            "is_online": profile.is_online,
        }

    @extend_schema_field(serializers.IntegerField())
    def get_patients_count(self, obj: User) -> int:
        return obj.patient_profiles.count()


class UserMeUpdateSerializer(serializers.ModelSerializer):
    phone = serializers.CharField(max_length=20, required=False, allow_null=True, allow_blank=True)

    class Meta:
        model = User
        fields = ["full_name", "phone", "preferred_language", "fcm_token"]

    def validate_phone(self, value):
        normalized = normalize_phone(value)
        if normalized is None:
            return None
        qs = User.objects.filter(phone=normalized)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("A user with this phone number already exists.")
        return normalized


class RegisterSerializer(serializers.Serializer):
    full_name = serializers.CharField(max_length=150)
    email = serializers.EmailField()
    phone = serializers.CharField(max_length=20, required=False, allow_null=True, allow_blank=True)
    password = serializers.CharField(write_only=True, min_length=8)
    preferred_language = serializers.ChoiceField(
        choices=User.Language.choices,
        default=User.Language.EN,
        required=False,
    )

    def validate_email(self, value):
        email = value.strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise serializers.ValidationError("A user with this email already exists.")
        return email

    def validate_phone(self, value):
        normalized = normalize_phone(value)
        if normalized is None:
            return None
        if User.objects.filter(phone=normalized).exists():
            raise serializers.ValidationError("A user with this phone number already exists.")
        return normalized

    def create(self, validated_data):
        password = validated_data.pop("password")
        return User.objects.create_user(
            password=password,
            role=User.Role.UNASSIGNED,
            onboarding_step=User.OnboardingStep.REGISTERED,
            **validated_data,
        )


class LoginSerializer(serializers.Serializer):
    identifier = serializers.CharField()
    password = serializers.CharField(write_only=True)

    def validate(self, attrs):
        raw_identifier = attrs["identifier"].strip()
        password = attrs["password"]
        normalized = normalize_phone(raw_identifier)

        query = Q(email__iexact=raw_identifier) | Q(phone=raw_identifier)
        if normalized:
            query |= Q(phone=normalized)

        user = User.objects.filter(query).first()
        if not user or not user.check_password(password):
            attrs["user"] = None
            return attrs

        if not user.is_active or user.deleted_at is not None:
            attrs["user"] = None
            return attrs

        attrs["user"] = user
        return attrs


class AuthResponseSerializer(serializers.Serializer):
    tokens = TokenPairSerializer()
    user = UserMeSerializer()


class OnboardingStatusSerializer(serializers.Serializer):
    role = serializers.CharField()
    onboarding_step = serializers.CharField()
    next_route = serializers.CharField()
    approval_status = serializers.CharField(allow_null=True)
    rejection_reason = serializers.CharField(allow_null=True)


class SelectRoleSerializer(serializers.Serializer):
    ALLOWED_SELF_ASSIGN_ROLES = (
        User.Role.PATIENT_FAMILY,
        User.Role.COMPANION,
    )

    role = serializers.CharField()

    def validate_role(self, value):
        if value not in self.ALLOWED_SELF_ASSIGN_ROLES:
            raise serializers.ValidationError(
                "Invalid role selection. Only 'patient_family' or 'companion' is allowed."
            )
        return value


class PatientSetupResponseSerializer(serializers.Serializer):
    user = UserMeSerializer()
    patient = PatientProfileSerializer()


class CompanionSubmitResponseSerializer(serializers.Serializer):
    user = UserMeSerializer()
    companion = CompanionProfileSerializer()


class DetailMessageSerializer(serializers.Serializer):
    detail = serializers.CharField()
