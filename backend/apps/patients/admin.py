from django.contrib import admin

from apps.patients.models import PatientProfile


@admin.register(PatientProfile)
class PatientProfileAdmin(admin.ModelAdmin):
    list_display = (
        "full_name",
        "family_user",
        "age",
        "gender",
        "relationship",
        "area",
        "phone",
        "is_default",
        "created_at",
    )
    list_filter = ("gender", "area", "is_default", "created_at")
    search_fields = (
        "full_name",
        "phone",
        "area",
        "relationship",
        "family_user__email",
        "family_user__full_name",
    )
    readonly_fields = ("id", "created_at", "updated_at")
