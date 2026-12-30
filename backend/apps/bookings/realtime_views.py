import uuid

from django.contrib.gis.geos import Point
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import User
from apps.accounts.permissions import IsApprovedCompanion
from apps.accounts.serializers import DetailMessageSerializer
from apps.bookings.livekit_utils import generate_livekit_access_token
from apps.bookings.models import Booking, CallSession, LiveLocation, LocationHistory
from apps.bookings.serializers import (
    BookingLocationGetResponseSerializer,
    CallEndSerializer,
    CallInitiateSerializer,
    CallSessionSerializer,
    CallSessionWithLiveKitSerializer,
    LiveLocationPostResponseSerializer,
    LiveLocationUpdateSerializer,
)
from apps.bookings.views import _booking_base_queryset

LIVE_GPS_ACTIVE_STATUSES = [
    Booking.Status.ON_THE_WAY,
    Booking.Status.ARRIVED,
    Booking.Status.IN_APPOINTMENT,
    Booking.Status.RETURNING,
]

CALL_ALLOWED_BOOKING_STATUSES = [
    Booking.Status.COMPANION_ASSIGNED,
    Booking.Status.ON_THE_WAY,
    Booking.Status.ARRIVED,
    Booking.Status.IN_APPOINTMENT,
    Booking.Status.RETURNING,
]


class BookingLocationView(APIView):
    def get_permissions(self):
        if self.request.method == "POST":
            return [IsApprovedCompanion()]
        return [IsAuthenticated()]

    @extend_schema(
        tags=["Live Tracking"],
        summary="Emit live GPS coordinates for an active trip (assigned companion)",
        request=LiveLocationUpdateSerializer,
        responses={
            200: LiveLocationPostResponseSerializer,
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
                {"detail": "Only the assigned companion can update live location for this booking."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if booking.status not in LIVE_GPS_ACTIVE_STATUSES:
            return Response(
                {
                    "detail": (
                        f"Live GPS updates are not allowed while booking status is '{booking.status}'."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        if booking.auto_stop_at and timezone.now() > booking.auto_stop_at:
            return Response(
                {
                    "detail": (
                        "Live GPS tracking window (8 hours) has expired for this trip."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = LiveLocationUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        point = Point(float(data["lng"]), float(data["lat"]), srid=4326)
        heading = data.get("heading")
        speed = data.get("speed")

        live_loc, _ = LiveLocation.objects.update_or_create(
            booking=booking,
            defaults={
                "point": point,
                "heading": heading,
                "speed": speed,
            },
        )
        LocationHistory.objects.create(booking=booking, point=point)

        companion.last_known_location = point
        companion.save(update_fields=["last_known_location", "updated_at"])

        return Response(
            {
                "lat": live_loc.point.y,
                "lng": live_loc.point.x,
                "heading": live_loc.heading,
                "speed": live_loc.speed,
                "updated_at": live_loc.updated_at,
                "auto_stop_at": booking.auto_stop_at,
            },
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        tags=["Live Tracking"],
        summary="Get latest live GPS coordinates and optional trail history for a booking",
        parameters=[
            OpenApiParameter(
                name="include_history",
                type=OpenApiTypes.BOOL,
                location=OpenApiParameter.QUERY,
                required=False,
                description="Include the last 50 GPS breadcrumbs ordered oldest to newest.",
            )
        ],
        responses={
            200: BookingLocationGetResponseSerializer,
            403: DetailMessageSerializer,
        },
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
                {"detail": "You do not have permission to view live location for this booking."},
                status=status.HTTP_403_FORBIDDEN,
            )

        live_loc = LiveLocation.objects.filter(booking=booking).first()
        live_payload = (
            {
                "lat": live_loc.point.y,
                "lng": live_loc.point.x,
                "heading": live_loc.heading,
                "speed": live_loc.speed,
                "updated_at": live_loc.updated_at,
            }
            if live_loc
            else None
        )

        include_history = (
            request.query_params.get("include_history", "false").strip().lower()
            in ("true", "1", "yes")
        )
        history_payload = None
        if include_history:
            recent = list(
                LocationHistory.objects.filter(booking=booking).order_by("-recorded_at")[:50]
            )
            recent.reverse()
            history_payload = [
                {
                    "lat": item.point.y,
                    "lng": item.point.x,
                    "recorded_at": item.recorded_at,
                }
                for item in recent
            ]

        return Response(
            {
                "booking_id": str(booking.id),
                "booking_status": booking.status,
                "auto_stop_at": booking.auto_stop_at,
                "live_location": live_payload,
                "history": history_payload,
            },
            status=status.HTTP_200_OK,
        )


class CallInitiateView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Calls"],
        summary="Initiate an audio or video call session for an active booking",
        request=CallInitiateSerializer,
        responses={
            201: CallSessionWithLiveKitSerializer,
            400: DetailMessageSerializer,
            403: DetailMessageSerializer,
        },
    )
    @transaction.atomic
    def post(self, request):
        serializer = CallInitiateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        booking = get_object_or_404(
            _booking_base_queryset(), pk=serializer.validated_data["booking"]
        )
        call_type = serializer.validated_data.get("call_type", CallSession.CallType.AUDIO)

        if booking.companion_id is None or booking.status not in CALL_ALLOWED_BOOKING_STATUSES:
            return Response(
                {
                    "detail": (
                        "Calls can only be initiated when a companion is assigned and the "
                        "booking is active."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        user = request.user
        companion_user = booking.companion.user
        if user.id == booking.family_user_id:
            caller = booking.family_user
            receiver = companion_user
        elif user.id == companion_user.id:
            caller = companion_user
            receiver = booking.family_user
        else:
            return Response(
                {"detail": "Only the booking owner or assigned companion can initiate a call."},
                status=status.HTTP_403_FORBIDDEN,
            )

        room_name = f"carely-{booking.id.hex[:8]}-{uuid.uuid4().hex[:6]}"
        session = CallSession.objects.create(
            booking=booking,
            caller=caller,
            receiver=receiver,
            room_name=room_name,
            call_type=call_type,
            status=CallSession.Status.RINGING,
        )
        livekit = generate_livekit_access_token(
            room_name=session.room_name,
            identity=str(caller.id),
            participant_name=caller.full_name,
        )

        return Response(
            {
                "session": CallSessionSerializer(session).data,
                "livekit": livekit,
            },
            status=status.HTTP_201_CREATED,
        )


class CallAnswerView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Calls"],
        summary="Answer a ringing call session (receiver only)",
        request=None,
        responses={
            200: CallSessionWithLiveKitSerializer,
            400: DetailMessageSerializer,
            403: DetailMessageSerializer,
        },
    )
    @transaction.atomic
    def post(self, request, pk):
        session = get_object_or_404(
            CallSession.objects.select_related("caller", "receiver", "booking"), pk=pk
        )

        if session.receiver_id != request.user.id:
            return Response(
                {"detail": "Only the call receiver can answer this call."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if session.status != CallSession.Status.RINGING:
            return Response(
                {"detail": f"Cannot answer a call in '{session.status}' status."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        session.status = CallSession.Status.ANSWERED
        session.started_at = timezone.now()
        session.save(update_fields=["status", "started_at"])

        livekit = generate_livekit_access_token(
            room_name=session.room_name,
            identity=str(request.user.id),
            participant_name=request.user.full_name,
        )
        return Response(
            {
                "session": CallSessionSerializer(session).data,
                "livekit": livekit,
            },
            status=status.HTTP_200_OK,
        )


class CallEndView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Calls"],
        summary="End, reject, or mark a call session missed/failed",
        request=CallEndSerializer,
        responses={
            200: CallSessionSerializer,
            403: DetailMessageSerializer,
        },
    )
    @transaction.atomic
    def post(self, request, pk):
        session = get_object_or_404(
            CallSession.objects.select_related("caller", "receiver", "booking"), pk=pk
        )
        user = request.user
        is_participant = user.id in (session.caller_id, session.receiver_id)
        is_ops = user.role in (User.Role.MANAGER, User.Role.SUPER_ADMIN)

        if not (is_participant or is_ops):
            return Response(
                {"detail": "You do not have permission to end this call session."},
                status=status.HTTP_403_FORBIDDEN,
            )

        serializer = CallEndSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        end_reason = serializer.validated_data.get("end_reason", CallSession.Status.ENDED)

        now = timezone.now()
        session.status = end_reason
        session.ended_at = now
        if session.started_at:
            session.duration_seconds = max(
                0, int((now - session.started_at).total_seconds())
            )
        session.save(update_fields=["status", "ended_at", "duration_seconds"])

        return Response(CallSessionSerializer(session).data, status=status.HTTP_200_OK)


class BookingCallHistoryView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Calls"],
        summary="List call session history for a booking",
        responses={
            200: CallSessionSerializer(many=True),
            403: DetailMessageSerializer,
        },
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
                {"detail": "You do not have permission to view call history for this booking."},
                status=status.HTTP_403_FORBIDDEN,
            )

        sessions = CallSession.objects.select_related("caller", "receiver").filter(
            booking=booking
        )
        return Response(
            CallSessionSerializer(sessions, many=True).data,
            status=status.HTTP_200_OK,
        )
