from django.urls import path

from apps.bookings.views import (
    CompanionBookingListView,
    CompanionBookingRespondView,
    CompanionBookingStatusView,
)
from apps.companions.views import CompanionAvailabilityView

urlpatterns = [
    path("availability/", CompanionAvailabilityView.as_view(), name="companion-availability"),
    path("bookings/", CompanionBookingListView.as_view(), name="companion-booking-list"),
    path(
        "bookings/<uuid:pk>/respond/",
        CompanionBookingRespondView.as_view(),
        name="companion-booking-respond",
    ),
    path(
        "bookings/<uuid:pk>/status/",
        CompanionBookingStatusView.as_view(),
        name="companion-booking-status",
    ),
]
