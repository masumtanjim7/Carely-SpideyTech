from django.urls import path

from apps.bookings.views import (
    DispatchBookingAssignView,
    DispatchBookingCandidatesView,
    DispatchBookingListView,
)

urlpatterns = [
    path("bookings/", DispatchBookingListView.as_view(), name="dispatch-booking-list"),
    path(
        "bookings/<uuid:pk>/candidates/",
        DispatchBookingCandidatesView.as_view(),
        name="dispatch-booking-candidates",
    ),
    path(
        "bookings/<uuid:pk>/assign/",
        DispatchBookingAssignView.as_view(),
        name="dispatch-booking-assign",
    ),
]
