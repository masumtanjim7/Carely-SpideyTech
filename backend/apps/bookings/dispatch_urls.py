from django.urls import path

from apps.bookings.views import (
    DispatchBookingAssignView,
    DispatchBookingCandidatesView,
    DispatchBookingListView,
)
from apps.medicine.views import (
    DispatchMedicineOrderListView,
    DispatchMedicineOrderQuoteView,
)
from apps.operations.views import (
    DispatchPaymentListView,
    DispatchPaymentVerifyView,
    DispatchSupportTicketListView,
    DispatchSupportTicketUpdateView,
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
    path(
        "medicine-orders/",
        DispatchMedicineOrderListView.as_view(),
        name="dispatch-medicine-order-list",
    ),
    path(
        "medicine-orders/<uuid:pk>/quote/",
        DispatchMedicineOrderQuoteView.as_view(),
        name="dispatch-medicine-order-quote",
    ),
    path("payments/", DispatchPaymentListView.as_view(), name="dispatch-payment-list"),
    path(
        "payments/<uuid:pk>/verify/",
        DispatchPaymentVerifyView.as_view(),
        name="dispatch-payment-verify",
    ),
    path(
        "support-tickets/",
        DispatchSupportTicketListView.as_view(),
        name="dispatch-support-ticket-list",
    ),
    path(
        "support-tickets/<uuid:pk>/",
        DispatchSupportTicketUpdateView.as_view(),
        name="dispatch-support-ticket-update",
    ),
]
