from django.urls import path

from apps.operations.views import SupportTicketListCreateView

urlpatterns = [
    path("tickets/", SupportTicketListCreateView.as_view(), name="support-ticket-list-create"),
]
