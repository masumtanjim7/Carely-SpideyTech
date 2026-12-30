from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from apps.accounts.models import User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    ordering = ("-created_at",)
    list_display = (
        "email",
        "full_name",
        "phone",
        "role",
        "onboarding_step",
        "preferred_language",
        "is_staff",
        "is_active",
        "created_at",
    )
    list_filter = (
        "role",
        "onboarding_step",
        "preferred_language",
        "is_staff",
        "is_active",
        "is_superuser",
    )
    search_fields = ("email", "full_name", "phone")
    readonly_fields = ("id", "created_at", "updated_at", "last_login")

    fieldsets = (
        (None, {"fields": ("id", "email", "password")}),
        (
            "Personal Info",
            {"fields": ("full_name", "phone", "preferred_language", "fcm_token")},
        ),
        (
            "Carely Role & Onboarding",
            {"fields": ("role", "onboarding_step", "created_by", "deleted_at")},
        ),
        (
            "Permissions",
            {
                "fields": (
                    "is_active",
                    "is_staff",
                    "is_superuser",
                    "groups",
                    "user_permissions",
                )
            },
        ),
        (
            "Important Dates",
            {"fields": ("last_login", "created_at", "updated_at")},
        ),
    )

    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": (
                    "email",
                    "full_name",
                    "phone",
                    "role",
                    "onboarding_step",
                    "preferred_language",
                    "password1",
                    "password2",
                    "is_staff",
                    "is_active",
                ),
            },
        ),
    )
