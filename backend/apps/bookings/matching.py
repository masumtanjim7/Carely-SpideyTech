from datetime import timedelta

from django.contrib.gis.db.models import PointField
from django.contrib.gis.db.models.functions import Distance
from django.contrib.gis.measure import D
from django.db.models import DateTimeField, ExpressionWrapper, F, Q
from django.db.models.functions import Coalesce

from apps.bookings.models import Booking
from apps.companions.models import CompanionProfile

ACTIVE_BOOKING_STATUSES = [
    Booking.Status.COMPANION_ASSIGNED,
    Booking.Status.ON_THE_WAY,
    Booking.Status.ARRIVED,
    Booking.Status.IN_APPOINTMENT,
    Booking.Status.RETURNING,
]


def get_booking_window(booking: Booking):
    start = booking.scheduled_at
    if booking.estimated_end_at:
        end = booking.estimated_end_at
    else:
        duration_hours = booking.package.duration_hours if booking.package else 4
        end = start + timedelta(hours=duration_hours)
    return start, end


def get_overlapping_bookings_queryset(booking: Booking):
    target_start, target_end = get_booking_window(booking)
    effective_end = Coalesce(
        F("estimated_end_at"),
        ExpressionWrapper(
            F("scheduled_at") + timedelta(hours=4),
            output_field=DateTimeField(),
        ),
    )
    return (
        Booking.objects.filter(
            status__in=ACTIVE_BOOKING_STATUSES,
            companion__isnull=False,
        )
        .exclude(pk=booking.pk)
        .annotate(effective_end=effective_end)
        .filter(
            scheduled_at__lt=target_end,
            effective_end__gt=target_start,
        )
    )


def has_overlapping_active_booking(
    companion: CompanionProfile, booking: Booking
) -> bool:
    return get_overlapping_bookings_queryset(booking).filter(
        companion=companion
    ).exists()


def get_ranked_companions_for_booking(
    booking: Booking,
    radius_km: float = 10.0,
    include_offline: bool = False,
) -> list[dict]:
    radius_km = float(radius_km)

    qs = (
        CompanionProfile.objects.select_related("user")
        .filter(
            approval_status=CompanionProfile.ApprovalStatus.APPROVED,
            user__is_active=True,
            user__deleted_at__isnull=True,
        )
        .filter(Q(last_known_location__isnull=False) | Q(base_location__isnull=False))
    )

    if not include_offline:
        qs = qs.filter(is_online=True)

    if booking.gender_preference in (
        Booking.GenderPreference.MALE,
        Booking.GenderPreference.FEMALE,
    ):
        qs = qs.filter(gender=booking.gender_preference)

    reference_point = Coalesce(
        F("last_known_location"),
        F("base_location"),
        output_field=PointField(srid=4326, geography=True),
    )

    candidates = list(
        qs.annotate(
            reference_point=reference_point,
            distance=Distance(reference_point, booking.pickup_point),
        ).filter(distance__lte=D(km=radius_km))
    )

    if not candidates:
        return []

    candidate_ids = [c.id for c in candidates]
    conflicting_ids = set(
        get_overlapping_bookings_queryset(booking)
        .filter(companion_id__in=candidate_ids)
        .values_list("companion_id", flat=True)
    )

    pickup_area_normalized = (booking.pickup_area or "").strip().lower()
    ranked = []

    for companion in candidates:
        distance_km_raw = float(companion.distance.km)
        distance_km = round(distance_km_raw, 2)

        if radius_km > 0:
            distance_score = round(
                max(0.0, 1.0 - (distance_km_raw / radius_km)) * 45.0, 2
            )
        else:
            distance_score = 0.0

        rating_score = round((float(companion.average_rating) / 5.0) * 30.0, 2)
        completion_score = round((float(companion.completion_rate) / 100.0) * 15.0, 2)

        preference_bonus = (
            5.0 if booking.preferred_companion_id == companion.id else 0.0
        )
        accessible_lower = {
            str(area).strip().lower() for area in (companion.accessible_areas or [])
        }
        area_bonus = 5.0 if pickup_area_normalized and pickup_area_normalized in accessible_lower else 0.0

        total_score = round(
            distance_score + rating_score + completion_score + preference_bonus + area_bonus,
            2,
        )

        ranked.append(
            {
                "companion_id": str(companion.id),
                "full_name": companion.user.full_name,
                "phone": companion.user.phone,
                "gender": companion.gender,
                "is_online": companion.is_online,
                "distance_km": distance_km,
                "average_rating": float(companion.average_rating),
                "completion_rate": float(companion.completion_rate),
                "total_trips": companion.total_trips,
                "has_time_conflict": companion.id in conflicting_ids,
                "total_score": total_score,
                "score_breakdown": {
                    "distance_score": distance_score,
                    "rating_score": rating_score,
                    "completion_score": completion_score,
                    "preference_bonus": preference_bonus,
                    "area_bonus": area_bonus,
                    "total_score": total_score,
                },
            }
        )

    ranked.sort(
        key=lambda item: (item["has_time_conflict"], -item["total_score"], item["distance_km"])
    )
    return ranked
