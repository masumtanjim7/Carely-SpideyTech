from django.db import connection
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers, status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView


class HealthCheckView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(
        summary="Health Check",
        description="Checks Carely API availability and verifies PostGIS database connectivity.",
        responses={
            200: inline_serializer(
                name="HealthCheckResponse",
                fields={
                    "status": serializers.CharField(),
                    "service": serializers.CharField(),
                    "postgis_version": serializers.CharField(),
                },
            )
        },
    )
    def get(self, request):
        with connection.cursor() as cursor:
            cursor.execute("SELECT PostGIS_Version();")
            postgis_version = cursor.fetchone()[0]

        return Response(
            {
                "status": "ok",
                "service": "Carely API",
                "postgis_version": postgis_version,
            },
            status=status.HTTP_200_OK,
        )
