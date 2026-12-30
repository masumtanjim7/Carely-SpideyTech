from datetime import timedelta

from django.db import transaction
from django.db.models import F
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import User
from apps.accounts.permissions import (
    IsApprovedCompanion,
    IsManagerOrSuperAdmin,
    IsPatientFamily,
)
from apps.accounts.serializers import DetailMessageSerializer
from apps.bookings.matching import (
    get_ranked_companions_for_booking,
    has_overlapping_active_booking,
)
from apps.bookings.models import Booking, BookingStatusHistory, ServicePackage
from apps.bookings.serializers import (
    BookingCancelSerializer,
    BookingCreateSerializer,
    BookingDetailSerializer,
    BookingListSerializer,
    CompanionRespondSerializer,
    CompanionTripStatusSerializer,
    DispatchAssignSerializer,
    DispatchCandidatesResponseSerializer,
    ServicePackageSerializer,
)
from apps.companions.models import CompanionProfile
from apps.operations.models import AuditLog

ALLOWED_COMPANION_TRANSITIONS = {
    Booking.Status.COMPANION_ASSIGNED: Booking.Status.ON_THE_WAY,
    Booking.Status.ON_THE_WAY: Booking.Status.ARRIVED,
    Booking.Status.ARRIVED: Booking.Status.IN_APPOINTMENT,
    Booking.Status.IN_APPOINTMENT: Booking.Status.RETURNING,
    Booking.Status.RETURNING: Booking.Status.COMPLETED,
}


def _booking_base_queryset():
    return Booking.objects.select_related(
        "family_user",
        "patient",
        "companion__user",
        "assigned_by",
        "package",
    ).prefetch_related("status_history__changed_by")


class ServicePackageListView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(
        tags=["Bookings"],
        summary="List active Carely service packages",
        responses={200: ServicePackageSerializer(many=True)},
    )
    def get(self, request):
        packages = ServicePackage.objects.filter(is_active=True)
        return Response(
            ServicePackageSerializer(packages, many=True).data,
            status=status.HTTP_200_OK,
        )


class BookingListCreateView(APIView):
    permission_classes = [IsPatientFamily]

    @extend_schema(
        tags=["Bookings"],
        summary="List bookings for the authenticated patient/family user",
        parameters=[
            OpenApiParameter(
                name="status",
                type=OpenApiTypes.STR,
                location=OpenApiParameter.QUERY,
                required=False,
                description="Filter bookings by status.",
            )
        ],
        responses={200: BookingListSerializer(many=True)},
    )
    def get(self, request):
        qs = _booking_base_queryset().filter(family_user=request.user).order_by("-created_at")
        booking_status = request.query_params.get("status")
        if booking_status:
            qs = qs.filter(status=booking_status)
        return Response(
            BookingListSerializer(qs, many=True).data,
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        tags=["Bookings"],
        summary="Create a new medical companion booking",
        request=BookingCreateSerializer,
        responses={201: BookingDetailSerializer},
    )
    @transaction.atomic
    def post(self, request):
        serializer = BookingCreateSerializer(
            data=request.data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        booking = serializer.save()
        booking = _booking_base_queryset().get(pk=booking.pk)
        return Response(
            BookingDetailSerializer(booking).data,
            status=status.HTTP_201_CREATED,
        )


class BookingDetailView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Bookings"],
        summary="Retrieve full booking details with status history",
        responses={200: BookingDetailSerializer, 403: DetailMessageSerializer},
    )
    def get(self, request, pk):
        booking = get_object_or_404(_booking_base_queryset(), pk=pk)
        user = request.user
        is_owner = booking.family_user_id == user.id
        is_assigned_companion = (
            booking.companion_id is not None and booking.companion.user_id == user.id
        )
        is_ops = user.role in (User.Role.MANAGER, User.Role.SUPER_ADMIN)

        if not (is_owner or is_assigned_companion or is_ops):
            return Response(
                {"detail": "You do not have permission to view this booking."},
                status=status.HTTP_403_FORBIDDEN,
            )

        return Response(
            BookingDetailSerializer(booking).data,
            status=status.HTTP_200_OK,
        )


class BookingCancelView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Bookings"],
        summary="Cancel a booking (booking owner or operations staff)",
        request=BookingCancelSerializer,
        responses={
            200: BookingDetailSerializer,
            400: DetailMessageSerializer,
            403: DetailMessageSerializer,
        },
    )
    @transaction.atomic
    def post(self, request, pk):
        booking = get_object_or_404(_booking_base_queryset(), pk=pk)
        user = request.user
        is_owner = booking.family_user_id == user.id
        is_ops = user.role in (User.Role.MANAGER, User.Role.SUPER_ADMIN)

        if not (is_owner or is_ops):
            return Response(
                {"detail": "Only the booking owner or operations staff can cancel this booking."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if booking.status in (Booking.Status.COMPLETED, Booking.Status.CANCELLED):
            return Response(
                {"detail": f"Cannot cancel a booking that is already '{booking.status}'."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = BookingCancelSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        reason = serializer.validated_data.get("cancellation_reason", "")

        old_status = booking.status
        booking.status = Booking.Status.CANCELLED
        booking.cancellation_reason = reason
        booking.save(update_fields=["status", "cancellation_reason", "updated_at"])

        BookingStatusHistory.objects.create(
            booking=booking,
            from_status=old_status,
            to_status=Booking.Status.CANCELLED,
            changed_by=user,
            note=reason or "Booking cancelled.",
        )
        AuditLog.objects.create(
            actor=user,
            action="booking_cancelled",
            target_model="bookings.Booking",
            target_id=str(booking.id),
            metadata={"from_status": old_status, "cancellation_reason": reason},
        )

        booking = _booking_base_queryset().get(pk=booking.pk)
        return Response(
            BookingDetailSerializer(booking).data,
            status=status.HTTP_200_OK,
        )


class DispatchBookingListView(APIView):
    permission_classes = [IsManagerOrSuperAdmin]

    @extend_schema(
        tags=["Dispatch"],
        summary="List all bookings for Carely operations dispatch",
        parameters=[
            OpenApiParameter(
                name="status",
                type=OpenApiTypes.STR,
                location=OpenApiParameter.QUERY,
                required=False,
            ),
            OpenApiParameter(
                name="unassigned",
                type=OpenApiTypes.BOOL,
                location=OpenApiParameter.QUERY,
                required=False,
            ),
            OpenApiParameter(
                name="pickup_area",
                type=OpenApiTypes.STR,
                location=OpenApiParameter.QUERY,
                required=False,
            ),
        ],
        responses={200: BookingListSerializer(many=True)},
    )
    def get(self, request):
        qs = _booking_base_queryset().order_by("-created_at")

        booking_status = request.query_params.get("status")
        if booking_status:
            qs = qs.filter(status=booking_status)

        unassigned = request.query_params.get("unassigned")
        if unassigned is not None:
            val = unassigned.strip().lower()
            if val in ("true", "1", "yes"):
                qs = qs.filter(companion__isnull=True)
            elif val in ("false", "0", "no"):
                qs = qs.filter(companion__isnull=False)

        pickup_area = request.query_params.get("pickup_area")
        if pickup_area:
            qs = qs.filter(pickup_area__icontains=pickup_area.strip())

        return Response(
            BookingListSerializer(qs, many=True).data,
            status=status.HTTP_200_OK,
        )


class DispatchBookingCandidatesView(APIView):
    permission_classes = [IsManagerOrSuperAdmin]

    @extend_schema(
        tags=["Dispatch"],
        summary="Rank nearby companions for a booking using PostGIS matching",
        parameters=[
            OpenApiParameter(
                name="radius_km",
                type=OpenApiTypes.FLOAT,
                location=OpenApiParameter.QUERY,
                required=False,
                description="Search radius in kilometers (default 10, max 25).",
            ),
            OpenApiParameter(
                name="include_offline",
                type=OpenApiTypes.BOOL,
                location=OpenApiParameter.QUERY,
                required=False,
                description="Include offline approved companions (default false).",
            ),
        ],
        responses={
            200: DispatchCandidatesResponseSerializer,
            400: DetailMessageSerializer,
        },
    )
    def get(self, request, pk):
        booking = get_object_or_404(_booking_base_queryset(), pk=pk)

        raw_radius = request.query_params.get("radius_km", "10")
        try:
            radius_km = float(raw_radius)
        except ValueError:
            return Response(
                {"detail": "radius_km must be a valid number."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if radius_km <= 0 or radius_km > 25:
            return Response(
                {"detail": "radius_km must be greater than 0 and at most 25."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        raw_offline = request.query_params.get("include_offline", "false").strip().lower()
        include_offline = raw_offline in ("true", "1", "yes")

        candidates = get_ranked_companions_for_booking(
            booking=booking,
            radius_km=radius_km,
            include_offline=include_offline,
        )

        return Response(
            {
                "booking_id": str(booking.id),
                "radius_km": radius_km,
                "include_offline": include_offline,
                "count": len(candidates),
                "candidates": candidates,
            },
            status=status.HTTP_200_OK,
        )


class DispatchBookingAssignView(APIView):
    permission_classes = [IsManagerOrSuperAdmin]

    @extend_schema(
        tags=["Dispatch"],
        summary="Assign or reassign an approved companion to a booking",
        request=DispatchAssignSerializer,
        responses={
            200: BookingDetailSerializer,
            400: DetailMessageSerializer,
            409: DetailMessageSerializer,
        },
    )
    @transaction.atomic
    def post(self, request, pk):
        booking = get_object_or_404(_booking_base_queryset(), pk=pk)

        if booking.status in (Booking.Status.COMPLETED, Booking.Status.CANCELLED):
            return Response(
                {"detail": f"Cannot assign a companion to a '{booking.status}' booking."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = DispatchAssignSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        companion_id = serializer.validated_data["companion_id"]
        note = serializer.validated_data.get("note", "")

        companion = CompanionProfile.objects.select_related("user").filter(
            pk=companion_id
        ).first()
        if (
            not companion
            or companion.approval_status != CompanionProfile.ApprovalStatus.APPROVED
            or not companion.user.is_active
            or companion.user.deleted_at is not None
        ):
            return Response(
                {"detail": "Selected companion is not found or not approved."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if has_overlapping_active_booking(companion, booking):
            return Response(
                {
                    "detail": (
                        "Companion already has an overlapping active booking during "
                        "this scheduled window."
                    )
                },
                status=status.HTTP_409_CONFLICT,
            )

        old_status = booking.status
        previous_companion_id = booking.companion_id

        booking.companion = companion
        booking.assigned_by = request.user
        booking.status = Booking.Status.COMPANION_ASSIGNED
        booking.save(update_fields=["companion", "assigned_by", "status", "updated_at"])

        BookingStatusHistory.objects.create(
            booking=booking,
            from_status=old_status,
            to_status=Booking.Status.COMPANION_ASSIGNED,
            changed_by=request.user,
            note=note or f"Assigned companion {companion.user.full_name}.",
        )
        AuditLog.objects.create(
            actor=request.user,
            action="booking_companion_assigned",
            target_model="bookings.Booking",
            target_id=str(booking.id),
            metadata={
                "companion_id": str(companion.id),
                "companion_email": companion.user.email,
                "previous_companion_id": (
                    str(previous_companion_id) if previous_companion_id else None
                ),
                "note": note,
            },
        )

        booking = _booking_base_queryset().get(pk=booking.pk)
        return Response(
            BookingDetailSerializer(booking).data,
            status=status.HTTP_200_OK,
        )


class CompanionBookingListView(APIView):
    permission_classes = [IsApprovedCompanion]

    @extend_schema(
        tags=["Companion"],
        summary="List bookings assigned to the authenticated companion",
        parameters=[
            OpenApiParameter(
                name="status",
                type=OpenApiTypes.STR,
                location=OpenApiParameter.QUERY,
                required=False,
            )
        ],
        responses={200: BookingListSerializer(many=True)},
    )
    def get(self, request):
        companion = request.user.companion_profile
        qs = _booking_base_queryset().filter(companion=companion).order_by("-scheduled_at")
        booking_status = request.query_params.get("status")
        if booking_status:
            qs = qs.filter(status=booking_status)
        return Response(
            BookingListSerializer(qs, many=True).data,
            status=status.HTTP_200_OK,
        )


class CompanionBookingRespondView(APIView):
    permission_classes = [IsApprovedCompanion]

    @extend_schema(
        tags=["Companion"],
        summary="Accept or decline an assigned booking",
        request=CompanionRespondSerializer,
        responses={
            200: BookingDetailSerializer,
            400: DetailMessageSerializer,
            403: DetailMessageSerializer,
        },
    )
    @transaction.atomic
    def post(self, request, pk):
        booking = get_object_or_404(_booking_base_queryset(), pk=pk)
        companion = request.user.companion_profile

        if booking.companion_id != companion.id:
            return Response(
                {"detail": "This booking is not assigned to you."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if booking.status != Booking.Status.COMPANION_ASSIGNED:
            return Response(
                {
                    "detail": (
                        "You can only respond to bookings in 'companion_assigned' status."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = CompanionRespondSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        decision = serializer.validated_data["decision"]
        note = serializer.validated_data.get("note", "")

        if decision == "accept":
            BookingStatusHistory.objects.create(
                booking=booking,
                from_status=Booking.Status.COMPANION_ASSIGNED,
                to_status=Booking.Status.COMPANION_ASSIGNED,
                changed_by=request.user,
                note=note or "Companion accepted assignment.",
            )
            AuditLog.objects.create(
                actor=request.user,
                action="companion_accepted_booking",
                target_model="bookings.Booking",
                target_id=str(booking.id),
                metadata={"companion_id": str(companion.id), "note": note},
            )
        else:
            booking.companion = None
            booking.status = Booking.Status.REQUESTED
            booking.save(update_fields=["companion", "status", "updated_at"])

            BookingStatusHistory.objects.create(
                booking=booking,
                from_status=Booking.Status.COMPANION_ASSIGNED,
                to_status=Booking.Status.REQUESTED,
                changed_by=request.user,
                note=note or "Companion declined assignment.",
            )
            AuditLog.objects.create(
                actor=request.user,
                action="companion_declined_booking",
                target_model="bookings.Booking",
                target_id=str(booking.id),
                metadata={"companion_id": str(companion.id), "note": note},
            )

        booking = _booking_base_queryset().get(pk=booking.pk)
        return Response(
            BookingDetailSerializer(booking).data,
            status=status.HTTP_200_OK,
        )


class CompanionBookingStatusView(APIView):
    permission_classes = [IsApprovedCompanion]

    @extend_schema(
        tags=["Companion"],
        summary="Advance assigned trip lifecycle status",
        request=CompanionTripStatusSerializer,
        responses={
            200: BookingDetailSerializer,
            400: DetailMessageSerializer,
            403: DetailMessageSerializer,
        },
    )
    @transaction.atomic
    def post(self, request, pk):
        booking = get_object_or_404(_booking_base_queryset(), pk=pk)
        companion = request.user.companion_profile

        if booking.companion_id != companion.id:
            return Response(
                {"detail": "This booking is not assigned to you."},
                status=status.HTTP_403_FORBIDDEN,
            )

        serializer = CompanionTripStatusSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        target_status = serializer.validated_data["status"]
        note = serializer.validated_data.get("note", "")

        expected_next = ALLOWED_COMPANION_TRANSITIONS.get(booking.status)
        if expected_next != target_status:
            return Response(
                {
                    "detail": (
                        f"Invalid status transition from '{booking.status}' to '{target_status}'."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        now = timezone.now()
        old_status = booking.status
        booking.status = target_status
        update_fields = ["status", "updated_at"]

        if target_status == Booking.Status.ON_THE_WAY:
            booking.trip_started_at = now
            booking.auto_stop_at = now + timedelta(hours=8)
            update_fields.extend(["trip_started_at", "auto_stop_at"])
        elif target_status == Booking.Status.COMPLETED:
            booking.trip_completed_at = now
            update_fields.append("trip_completed_at")
            CompanionProfile.objects.filter(pk=companion.pk).update(
                total_trips=F("total_trips") + 1
            )

        booking.save(update_fields=update_fields)

        BookingStatusHistory.objects.create(
            booking=booking,
            from_status=old_status,
            to_status=target_status,
            changed_by=request.user,
            note=note or f"Trip status updated to {target_status}.",
        )

        booking = _booking_base_queryset().get(pk=booking.pk)
        return Response(
            BookingDetailSerializer(booking).data,
            status=status.HTTP_200_OK,
        )
