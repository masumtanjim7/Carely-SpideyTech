from django.contrib.gis.geos import Point
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsApprovedCompanion
from apps.companions.serializers import CompanionAvailabilitySerializer


class CompanionAvailabilityView(APIView):
    permission_classes = [IsApprovedCompanion]

    @extend_schema(
        tags=["Companion"],
        summary="Update companion online availability and last known GPS location",
        request=CompanionAvailabilitySerializer,
        responses={200: CompanionAvailabilitySerializer},
    )
    def patch(self, request):
        serializer = CompanionAvailabilitySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        companion = request.user.companion_profile
        update_fields = ["updated_at"]

        if "is_online" in data:
            companion.is_online = data["is_online"]
            update_fields.append("is_online")

        if "lat" in data and "lng" in data:
            lat = data["lat"]
            lng = data["lng"]
            companion.last_known_location = (
                Point(float(lng), float(lat), srid=4326)
                if lat is not None and lng is not None
                else None
            )
            update_fields.append("last_known_location")

        companion.save(update_fields=update_fields)

        return Response(
            {
                "is_online": companion.is_online,
                "lat": (
                    companion.last_known_location.y
                    if companion.last_known_location
                    else None
                ),
                "lng": (
                    companion.last_known_location.x
                    if companion.last_known_location
                    else None
                ),
                "updated_at": companion.updated_at,
            },
            status=status.HTTP_200_OK,
        )
