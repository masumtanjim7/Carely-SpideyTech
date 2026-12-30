from django.urls import path

from apps.operations.views import PaymentListCreateView

urlpatterns = [
    path("", PaymentListCreateView.as_view(), name="payment-list-create"),
]
