from django.urls import path

from apps.bookings.views import (
    BookingCancelView,
    BookingDetailView,
    BookingListCreateView,
    ServicePackageListView,
)

urlpatterns = [
    path("packages/", ServicePackageListView.as_view(), name="booking-packages"),
    path("", BookingListCreateView.as_view(), name="booking-list-create"),
    path("<uuid:pk>/", BookingDetailView.as_view(), name="booking-detail"),
    path("<uuid:pk>/cancel/", BookingCancelView.as_view(), name="booking-cancel"),
]
