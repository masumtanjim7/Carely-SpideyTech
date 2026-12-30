from django.contrib import admin
from django.contrib.gis.admin import GISModelAdmin

from apps.medicine.models import MedicineOrder, MedicineOrderItem


class MedicineOrderItemInline(admin.TabularInline):
    model = MedicineOrderItem
    extra = 1


@admin.register(MedicineOrder)
class MedicineOrderAdmin(GISModelAdmin):
    list_display = (
        "id",
        "family_user",
        "patient",
        "delivery_area",
        "quoted_amount_bdt",
        "status",
        "verified_by",
        "created_at",
    )
    list_filter = ("status", "delivery_area", "created_at")
    search_fields = (
        "id",
        "family_user__email",
        "family_user__full_name",
        "patient__full_name",
        "delivery_area",
        "delivery_address",
    )
    readonly_fields = ("id", "created_at", "updated_at")
    inlines = (MedicineOrderItemInline,)


@admin.register(MedicineOrderItem)
class MedicineOrderItemAdmin(admin.ModelAdmin):
    list_display = ("medicine_name", "order", "quantity", "unit_price_bdt")
    search_fields = ("medicine_name", "order__id")
    readonly_fields = ("id",)
