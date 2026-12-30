from django.db import transaction
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import viewsets
from rest_framework.permissions import IsAuthenticated

from apps.patients.models import PatientProfile
from apps.patients.serializers import PatientProfileSerializer


@extend_schema_view(
    list=extend_schema(tags=["Patients"], summary="List patient profiles"),
    create=extend_schema(tags=["Patients"], summary="Create a patient profile"),
    retrieve=extend_schema(tags=["Patients"], summary="Retrieve a patient profile"),
    partial_update=extend_schema(tags=["Patients"], summary="Update a patient profile"),
    destroy=extend_schema(tags=["Patients"], summary="Delete a patient profile"),
)
class PatientProfileViewSet(viewsets.ModelViewSet):
    serializer_class = PatientProfileSerializer
    permission_classes = [IsAuthenticated]
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return PatientProfile.objects.none()
        return PatientProfile.objects.filter(family_user=self.request.user)

    @transaction.atomic
    def perform_create(self, serializer):
        patient = serializer.save(family_user=self.request.user)
        if patient.is_default:
            PatientProfile.objects.filter(family_user=self.request.user).exclude(
                pk=patient.pk
            ).update(is_default=False)

    @transaction.atomic
    def perform_update(self, serializer):
        patient = serializer.save()
        if patient.is_default:
            PatientProfile.objects.filter(family_user=self.request.user).exclude(
                pk=patient.pk
            ).update(is_default=False)
