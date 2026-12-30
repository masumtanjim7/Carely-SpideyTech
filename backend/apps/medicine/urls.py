from django.urls import path

from apps.medicine.views import (
    MedicineOrderCancelView,
    MedicineOrderDetailView,
    MedicineOrderListCreateView,
)

urlpatterns = [
    path("orders/", MedicineOrderListCreateView.as_view(), name="medicine-order-list-create"),
    path("orders/<uuid:pk>/", MedicineOrderDetailView.as_view(), name="medicine-order-detail"),
    path(
        "orders/<uuid:pk>/cancel/",
        MedicineOrderCancelView.as_view(),
        name="medicine-order-cancel",
    ),
]
