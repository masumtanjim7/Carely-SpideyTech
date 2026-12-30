from django.db import transaction
from django.shortcuts import get_object_or_404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import User
from apps.accounts.permissions import IsManagerOrSuperAdmin, IsPatientFamily
from apps.accounts.serializers import DetailMessageSerializer
from apps.medicine.models import MedicineOrder, MedicineOrderItem
from apps.medicine.serializers import (
    MedicineOrderCreateSerializer,
    MedicineOrderQuoteSerializer,
    MedicineOrderSerializer,
)
from apps.operations.models import AuditLog


def _medicine_order_queryset():
    return MedicineOrder.objects.select_related(
        "family_user", "patient", "verified_by"
    ).prefetch_related("items")


class MedicineOrderListCreateView(APIView):
    permission_classes = [IsPatientFamily]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    @extend_schema(
        tags=["Medicine"],
        summary="List medicine orders for the authenticated patient/family user",
        responses={200: MedicineOrderSerializer(many=True)},
    )
    def get(self, request):
        orders = _medicine_order_queryset().filter(family_user=request.user)
        return Response(
            MedicineOrderSerializer(
                orders, many=True, context={"request": request}
            ).data,
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        tags=["Medicine"],
        summary="Place a new medicine/prescription order",
        request=MedicineOrderCreateSerializer,
        responses={201: MedicineOrderSerializer},
    )
    @transaction.atomic
    def post(self, request):
        serializer = MedicineOrderCreateSerializer(
            data=request.data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        order = serializer.save()
        order = _medicine_order_queryset().get(pk=order.pk)
        return Response(
            MedicineOrderSerializer(order, context={"request": request}).data,
            status=status.HTTP_201_CREATED,
        )


class MedicineOrderDetailView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Medicine"],
        summary="Retrieve medicine order details",
        responses={200: MedicineOrderSerializer, 403: DetailMessageSerializer},
    )
    def get(self, request, pk):
        order = get_object_or_404(_medicine_order_queryset(), pk=pk)
        user = request.user
        is_owner = order.family_user_id == user.id
        is_ops = user.role in (User.Role.MANAGER, User.Role.SUPER_ADMIN)

        if not (is_owner or is_ops):
            return Response(
                {"detail": "You do not have permission to view this medicine order."},
                status=status.HTTP_403_FORBIDDEN,
            )

        return Response(
            MedicineOrderSerializer(order, context={"request": request}).data,
            status=status.HTTP_200_OK,
        )


class MedicineOrderCancelView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Medicine"],
        summary="Cancel a medicine order (owner or operations staff)",
        request=None,
        responses={
            200: MedicineOrderSerializer,
            400: DetailMessageSerializer,
            403: DetailMessageSerializer,
        },
    )
    @transaction.atomic
    def post(self, request, pk):
        order = get_object_or_404(_medicine_order_queryset(), pk=pk)
        user = request.user
        is_owner = order.family_user_id == user.id
        is_ops = user.role in (User.Role.MANAGER, User.Role.SUPER_ADMIN)

        if not (is_owner or is_ops):
            return Response(
                {"detail": "Only the order owner or operations staff can cancel this order."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if order.status in (
            MedicineOrder.Status.DELIVERED,
            MedicineOrder.Status.CANCELLED,
        ):
            return Response(
                {"detail": f"Cannot cancel a medicine order that is already '{order.status}'."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        old_status = order.status
        order.status = MedicineOrder.Status.CANCELLED
        order.save(update_fields=["status", "updated_at"])

        AuditLog.objects.create(
            actor=user,
            action="medicine_order_cancelled",
            target_model="medicine.MedicineOrder",
            target_id=str(order.id),
            metadata={"from_status": old_status},
        )

        order = _medicine_order_queryset().get(pk=order.pk)
        return Response(
            MedicineOrderSerializer(order, context={"request": request}).data,
            status=status.HTTP_200_OK,
        )


class DispatchMedicineOrderListView(APIView):
    permission_classes = [IsManagerOrSuperAdmin]

    @extend_schema(
        tags=["Dispatch"],
        summary="List medicine orders for Carely operations dispatch",
        parameters=[
            OpenApiParameter(
                name="status",
                type=OpenApiTypes.STR,
                location=OpenApiParameter.QUERY,
                required=False,
            ),
            OpenApiParameter(
                name="delivery_area",
                type=OpenApiTypes.STR,
                location=OpenApiParameter.QUERY,
                required=False,
            ),
        ],
        responses={200: MedicineOrderSerializer(many=True)},
    )
    def get(self, request):
        qs = _medicine_order_queryset()
        order_status = request.query_params.get("status")
        if order_status:
            qs = qs.filter(status=order_status)
        delivery_area = request.query_params.get("delivery_area")
        if delivery_area:
            qs = qs.filter(delivery_area__icontains=delivery_area.strip())
        return Response(
            MedicineOrderSerializer(qs, many=True, context={"request": request}).data,
            status=status.HTTP_200_OK,
        )


class DispatchMedicineOrderQuoteView(APIView):
    permission_classes = [IsManagerOrSuperAdmin]

    @extend_schema(
        tags=["Dispatch"],
        summary="Quote, verify, and update status on a medicine order",
        request=MedicineOrderQuoteSerializer,
        responses={200: MedicineOrderSerializer, 400: DetailMessageSerializer},
    )
    @transaction.atomic
    def patch(self, request, pk):
        order = get_object_or_404(_medicine_order_queryset(), pk=pk)
        serializer = MedicineOrderQuoteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        update_fields = ["verified_by", "updated_at"]
        order.verified_by = request.user

        if "quoted_amount_bdt" in data:
            order.quoted_amount_bdt = data["quoted_amount_bdt"]
            update_fields.append("quoted_amount_bdt")
        if "pharmacy_partner_note" in data:
            order.pharmacy_partner_note = data["pharmacy_partner_note"]
            update_fields.append("pharmacy_partner_note")
        if "status" in data:
            order.status = data["status"]
            update_fields.append("status")

        order.save(update_fields=update_fields)

        items_updates = data.get("items", [])
        if items_updates:
            order_items = {
                item.id: item
                for item in MedicineOrderItem.objects.filter(order=order)
            }
            for item_update in items_updates:
                item_obj = order_items.get(item_update["id"])
                if item_obj is None:
                    return Response(
                        {"detail": f"Item '{item_update['id']}' does not belong to this order."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                item_obj.unit_price_bdt = item_update["unit_price_bdt"]
                item_obj.save(update_fields=["unit_price_bdt"])

        AuditLog.objects.create(
            actor=request.user,
            action="medicine_order_quoted",
            target_model="medicine.MedicineOrder",
            target_id=str(order.id),
            metadata={
                "status": order.status,
                "quoted_amount_bdt": (
                    str(order.quoted_amount_bdt)
                    if order.quoted_amount_bdt is not None
                    else None
                ),
            },
        )

        order = _medicine_order_queryset().get(pk=order.pk)
        return Response(
            MedicineOrderSerializer(order, context={"request": request}).data,
            status=status.HTTP_200_OK,
        )
