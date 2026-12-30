from django.contrib import admin
from django.contrib.gis.admin import GISModelAdmin

from apps.bookings.models import (
    Booking,
    BookingStatusHistory,
    CallSession,
    LiveLocation,
    LocationHistory,
    ServicePackage,
)


class BookingStatusHistoryInline(admin.TabularInline):
    model = BookingStatusHistory
    extra = 0
    readonly_fields = ("from_status", "to_status", "changed_by", "note", "created_at")


@admin.register(ServicePackage)
class ServicePackageAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "slug",
        "service_type",
        "price_bdt",
        "duration_hours",
        "is_active",
    )
    list_filter = ("service_type", "is_active")
    search_fields = ("name", "slug", "description")
    prepopulated_fields = {"slug": ("name",)}
    readonly_fields = ("id",)


@admin.register(Booking)
class BookingAdmin(GISModelAdmin):
    list_display = (
        "id",
        "patient",
        "family_user",
        "companion",
        "pickup_area",
        "destination_hospital",
        "scheduled_at",
        "status",
    )
    list_filter = (
        "status",
        "gender_preference",
        "pickup_area",
        "non_clinical_consent_accepted",
        "scheduled_at",
    )
    search_fields = (
        "id",
        "patient__full_name",
        "family_user__email",
        "family_user__full_name",
        "companion__user__full_name",
        "pickup_area",
        "destination_hospital",
    )
    readonly_fields = ("id", "created_at", "updated_at")
    inlines = (BookingStatusHistoryInline,)


@admin.register(BookingStatusHistory)
class BookingStatusHistoryAdmin(admin.ModelAdmin):
    list_display = (
        "booking",
        "from_status",
        "to_status",
        "changed_by",
        "created_at",
    )
    list_filter = ("from_status", "to_status", "created_at")
    search_fields = ("booking__id", "changed_by__email", "note")
    readonly_fields = ("id", "created_at")


@admin.register(LiveLocation)
class LiveLocationAdmin(GISModelAdmin):
    list_display = ("booking", "heading", "speed", "updated_at")
    list_filter = ("updated_at",)
    search_fields = ("booking__id", "booking__patient__full_name")
    readonly_fields = ("updated_at",)


@admin.register(LocationHistory)
class LocationHistoryAdmin(GISModelAdmin):
    list_display = ("id", "booking", "recorded_at")
    list_filter = ("recorded_at",)
    search_fields = ("booking__id", "booking__patient__full_name")
    readonly_fields = ("id", "recorded_at")


@admin.register(CallSession)
class CallSessionAdmin(admin.ModelAdmin):
    list_display = (
        "room_name",
        "booking",
        "caller",
        "receiver",
        "call_type",
        "status",
        "duration_seconds",
        "started_at",
    )
    list_filter = ("call_type", "status", "started_at")
    search_fields = (
        "room_name",
        "booking__id",
        "caller__email",
        "receiver__email",
    )
    readonly_fields = ("id",)
