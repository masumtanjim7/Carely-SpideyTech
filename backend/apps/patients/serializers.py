from rest_framework import serializers

from apps.patients.models import PatientProfile


class PatientProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = PatientProfile
        fields = [
            "id",
            "full_name",
            "age",
            "gender",
            "phone",
            "relationship",
            "area",
            "address",
            "mobility_notes",
            "medical_notes",
            "is_default",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]
