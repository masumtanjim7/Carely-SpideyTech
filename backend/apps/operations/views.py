from decimal import Decimal

from django.db import transaction
from django.db.models import Avg
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsManagerOrSuperAdmin, IsPatientFamily
from apps.accounts.serializers import DetailMessageSerializer
from apps.bookings.models import Booking
from apps.operations.models import AuditLog, Payment, Review, SupportTicket
from apps.operations.serializers import (
    PaymentCreateSerializer,
    PaymentSerializer,
    PaymentVerifySerializer,
    ReviewCreateSerializer,
    ReviewSerializer,
    SupportTicketCreateSerializer,
    SupportTicketSerializer,
    SupportTicketUpdateSerializer,
)


class PaymentListCreateView(APIView):
    permission_classes = [IsPatientFamily]

    @extend_schema(
        tags=["Payments"],
        summary="List payments for the authenticated patient/family user",
        responses={200: PaymentSerializer(many=True)},
    )
    def get(self, request):
        payments = Payment.objects.select_related("user", "verified_by").filter(
            user=request.user
        )
        return Response(
            PaymentSerializer(payments, many=True).data,
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        tags=["Payments"],
        summary="Submit a manual bKash/Nagad or Cash/COD payment",
        request=PaymentCreateSerializer,
        responses={201: PaymentSerializer},
    )
    @transaction.atomic
    def post(self, request):
        serializer = PaymentCreateSerializer(
            data=request.data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        payment = serializer.save()
        return Response(
            PaymentSerializer(payment).data,
            status=status.HTTP_201_CREATED,
        )


class DispatchPaymentListView(APIView):
    permission_classes = [IsManagerOrSuperAdmin]

    @extend_schema(
        tags=["Dispatch"],
        summary="List all payments for Carely operations verification",
        parameters=[
            OpenApiParameter(
                name="status",
                type=OpenApiTypes.STR,
                location=OpenApiParameter.QUERY,
                required=False,
            ),
            OpenApiParameter(
                name="method",
                type=OpenApiTypes.STR,
                location=OpenApiParameter.QUERY,
                required=False,
            ),
        ],
        responses={200: PaymentSerializer(many=True)},
    )
    def get(self, request):
        qs = Payment.objects.select_related("user", "verified_by")
        pay_status = request.query_params.get("status")
        if pay_status:
            qs = qs.filter(status=pay_status)
        method = request.query_params.get("method")
        if method:
            qs = qs.filter(method=method)
        return Response(
            PaymentSerializer(qs, many=True).data,
            status=status.HTTP_200_OK,
        )


class DispatchPaymentVerifyView(APIView):
    permission_classes = [IsManagerOrSuperAdmin]

    @extend_schema(
        tags=["Dispatch"],
        summary="Verify or fail a submitted payment",
        request=PaymentVerifySerializer,
        responses={200: PaymentSerializer},
    )
    @transaction.atomic
    def post(self, request, pk):
        payment = get_object_or_404(
            Payment.objects.select_related("user", "verified_by"), pk=pk
        )
        serializer = PaymentVerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        decision = serializer.validated_data["decision"]

        payment.status = decision
        payment.verified_by = request.user
        payment.verified_at = timezone.now()
        payment.save(update_fields=["status", "verified_by", "verified_at", "updated_at"])

        AuditLog.objects.create(
            actor=request.user,
            action=f"payment_{decision}",
            target_model="operations.Payment",
            target_id=str(payment.id),
            metadata={
                "method": payment.method,
                "trx_id": payment.trx_id,
                "amount_bdt": str(payment.amount_bdt),
            },
        )
        return Response(PaymentSerializer(payment).data, status=status.HTTP_200_OK)


class BookingReviewCreateView(APIView):
    permission_classes = [IsPatientFamily]

    @extend_schema(
        tags=["Reviews"],
        summary="Rate and review the assigned companion after a completed booking",
        request=ReviewCreateSerializer,
        responses={
            201: ReviewSerializer,
            400: DetailMessageSerializer,
            403: DetailMessageSerializer,
        },
    )
    @transaction.atomic
    def post(self, request, pk):
        booking = get_object_or_404(
            Booking.objects.select_related("family_user", "companion__user"), pk=pk
        )

        if booking.family_user_id != request.user.id:
            return Response(
                {"detail": "Only the booking owner can submit a review."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if booking.status != Booking.Status.COMPLETED:
            return Response(
                {"detail": "Reviews can only be submitted after the booking is completed."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if booking.companion is None:
            return Response(
                {"detail": "This booking has no assigned companion to review."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if Review.objects.filter(booking=booking).exists():
            return Response(
                {"detail": "A review has already been submitted for this booking."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = ReviewCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        review = Review.objects.create(
            booking=booking,
            family_user=request.user,
            companion=booking.companion,
            rating=serializer.validated_data["rating"],
            comment=serializer.validated_data.get("comment", ""),
        )

        avg_rating = Review.objects.filter(companion=booking.companion).aggregate(
            avg=Avg("rating")
        )["avg"]
        if avg_rating is not None:
            booking.companion.average_rating = Decimal(f"{avg_rating:.2f}")
            booking.companion.save(update_fields=["average_rating", "updated_at"])

        review = Review.objects.select_related(
            "family_user", "companion__user"
        ).get(pk=review.pk)
        return Response(ReviewSerializer(review).data, status=status.HTTP_201_CREATED)


class SupportTicketListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Support"],
        summary="List support and SOS tickets for the authenticated user",
        responses={200: SupportTicketSerializer(many=True)},
    )
    def get(self, request):
        tickets = SupportTicket.objects.select_related("user", "handled_by").filter(
            user=request.user
        )
        return Response(
            SupportTicketSerializer(tickets, many=True).data,
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        tags=["Support"],
        summary="Create an SOS alert, manager callback request, or general support ticket",
        request=SupportTicketCreateSerializer,
        responses={201: SupportTicketSerializer},
    )
    @transaction.atomic
    def post(self, request):
        serializer = SupportTicketCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        ticket = SupportTicket.objects.create(
            user=request.user,
            booking=serializer.validated_data.get("booking"),
            ticket_type=serializer.validated_data["ticket_type"],
            message=serializer.validated_data["message"],
            status=SupportTicket.Status.OPEN,
        )

        if ticket.ticket_type == SupportTicket.TicketType.SOS:
            AuditLog.objects.create(
                actor=request.user,
                action="sos_triggered",
                target_model="operations.SupportTicket",
                target_id=str(ticket.id),
                metadata={
                    "booking_id": str(ticket.booking_id) if ticket.booking_id else None,
                    "message": ticket.message,
                },
            )

        return Response(
            SupportTicketSerializer(ticket).data,
            status=status.HTTP_201_CREATED,
        )


class DispatchSupportTicketListView(APIView):
    permission_classes = [IsManagerOrSuperAdmin]

    @extend_schema(
        tags=["Dispatch"],
        summary="List all support and SOS tickets for Carely operations",
        parameters=[
            OpenApiParameter(
                name="ticket_type",
                type=OpenApiTypes.STR,
                location=OpenApiParameter.QUERY,
                required=False,
            ),
            OpenApiParameter(
                name="status",
                type=OpenApiTypes.STR,
                location=OpenApiParameter.QUERY,
                required=False,
            ),
        ],
        responses={200: SupportTicketSerializer(many=True)},
    )
    def get(self, request):
        qs = SupportTicket.objects.select_related("user", "handled_by")
        ticket_type = request.query_params.get("ticket_type")
        if ticket_type:
            qs = qs.filter(ticket_type=ticket_type)
        ticket_status = request.query_params.get("status")
        if ticket_status:
            qs = qs.filter(status=ticket_status)
        return Response(
            SupportTicketSerializer(qs, many=True).data,
            status=status.HTTP_200_OK,
        )


class DispatchSupportTicketUpdateView(APIView):
    permission_classes = [IsManagerOrSuperAdmin]

    @extend_schema(
        tags=["Dispatch"],
        summary="Update support ticket status and assign operations handler",
        request=SupportTicketUpdateSerializer,
        responses={200: SupportTicketSerializer},
    )
    @transaction.atomic
    def patch(self, request, pk):
        ticket = get_object_or_404(
            SupportTicket.objects.select_related("user", "handled_by"), pk=pk
        )
        serializer = SupportTicketUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        old_status = ticket.status
        ticket.status = serializer.validated_data["status"]
        ticket.handled_by = request.user
        ticket.save(update_fields=["status", "handled_by", "updated_at"])

        AuditLog.objects.create(
            actor=request.user,
            action="support_ticket_updated",
            target_model="operations.SupportTicket",
            target_id=str(ticket.id),
            metadata={
                "ticket_type": ticket.ticket_type,
                "from_status": old_status,
                "to_status": ticket.status,
            },
        )
        return Response(SupportTicketSerializer(ticket).data, status=status.HTTP_200_OK)
