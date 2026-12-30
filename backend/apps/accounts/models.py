import uuid

from django.contrib.auth.models import (
    AbstractBaseUser,
    BaseUserManager,
    PermissionsMixin,
)
from django.db import models


class UserManager(BaseUserManager):
    def create_user(self, email, password=None, **extra_fields):
        if not email:
            raise ValueError("The Email field must be set.")
        email = self.normalize_email(email)
        if extra_fields.get("phone") == "":
            extra_fields["phone"] = None

        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault("role", User.Role.SUPER_ADMIN)
        extra_fields.setdefault("onboarding_step", User.OnboardingStep.COMPLETED)
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("is_active", True)

        if extra_fields.get("is_staff") is not True:
            raise ValueError("Superuser must have is_staff=True.")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_superuser=True.")

        return self.create_user(email, password, **extra_fields)


class User(AbstractBaseUser, PermissionsMixin):
    class Role(models.TextChoices):
        UNASSIGNED = "unassigned", "Unassigned"
        PATIENT_FAMILY = "patient_family", "Patient / Family"
        COMPANION = "companion", "Companion"
        MANAGER = "manager", "Manager"
        SUPER_ADMIN = "super_admin", "Super Admin"

    class OnboardingStep(models.TextChoices):
        REGISTERED = "registered", "Registered"
        ROLE_SELECTED = "role_selected", "Role Selected"
        PENDING_APPROVAL = "pending_approval", "Pending Approval"
        REJECTED = "rejected", "Rejected"
        COMPLETED = "completed", "Completed"

    class Language(models.TextChoices):
        EN = "en", "English"
        BN = "bn", "Bangla"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(unique=True)
    phone = models.CharField(max_length=20, unique=True, null=True, blank=True)
    full_name = models.CharField(max_length=150)
    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        default=Role.UNASSIGNED,
    )
    onboarding_step = models.CharField(
        max_length=20,
        choices=OnboardingStep.choices,
        default=OnboardingStep.REGISTERED,
    )
    preferred_language = models.CharField(
        max_length=5,
        choices=Language.choices,
        default=Language.EN,
    )
    fcm_token = models.TextField(blank=True, default="")
    created_by = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_users",
    )
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    deleted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["full_name"]

    class Meta:
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        if self.phone == "":
            self.phone = None
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.full_name} ({self.email})"
