from django.urls import path

from apps.bookings.realtime_views import BookingCallHistoryView, BookingLocationView
from apps.bookings.views import (
    BookingCancelView,
    BookingDetailView,
    BookingListCreateView,
    ServicePackageListView,
)
from apps.operations.views import BookingReviewCreateView

urlpatterns = [
    path("packages/", ServicePackageListView.as_view(), name="booking-packages"),
    path("", BookingListCreateView.as_view(), name="booking-list-create"),
    path("<uuid:pk>/", BookingDetailView.as_view(), name="booking-detail"),
    path("<uuid:pk>/cancel/", BookingCancelView.as_view(), name="booking-cancel"),
    path("<uuid:pk>/location/", BookingLocationView.as_view(), name="booking-location"),
    path("<uuid:pk>/calls/", BookingCallHistoryView.as_view(), name="booking-calls"),
    path("<uuid:pk>/review/", BookingReviewCreateView.as_view(), name="booking-review"),
]
