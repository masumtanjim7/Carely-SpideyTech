import io
import shutil
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from PIL import Image
from rest_framework import status
from rest_framework.test import APITestCase

from apps.accounts.models import User
from apps.companions.models import CompanionProfile
from apps.operations.models import AuditLog
from apps.patients.models import PatientProfile


def make_test_image(name="test.png") -> SimpleUploadedFile:
    buf = io.BytesIO()
    img = Image.new("RGB", (20, 20), color=(40, 120, 200))
    img.save(buf, format="PNG")
    buf.seek(0)
    return SimpleUploadedFile(name, buf.read(), content_type="image/png")


class CarelyAuthOnboardingPatientsTests(APITestCase):
    def setUp(self):
        self.temp_media = tempfile.mkdtemp(prefix="carely_test_media_")
        self.media_override = override_settings(MEDIA_ROOT=self.temp_media)
        self.media_override.enable()

    def tearDown(self):
        self.media_override.disable()
        shutil.rmtree(self.temp_media, ignore_errors=True)

    def _auth(self, token: str):
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")

    def test_1_register_login_by_email_and_phone_and_me(self):
        register_resp = self.client.post(
            "/api/v1/auth/register/",
            {
                "full_name": "Ayesha Rahman",
                "email": "Ayesha@Example.com",
                "phone": "+880 1711-223344",
                "password": "StrongPassword123!",
                "preferred_language": "bn",
            },
            format="json",
        )
        self.assertEqual(register_resp.status_code, status.HTTP_201_CREATED)
        data = register_resp.json()
        self.assertIn("tokens", data)
        self.assertIn("access", data["tokens"])
        self.assertIn("refresh", data["tokens"])
        self.assertEqual(data["user"]["email"], "ayesha@example.com")
        self.assertEqual(data["user"]["phone"], "+8801711223344")
        self.assertEqual(data["user"]["role"], "unassigned")
        self.assertEqual(data["user"]["onboarding_step"], "registered")
        self.assertEqual(data["user"]["next_route"], "role_selection")
        self.assertIsNone(data["user"]["companion_status"])
        self.assertEqual(data["user"]["patients_count"], 0)

        # Login by email (case-insensitive)
        login_email_resp = self.client.post(
            "/api/v1/auth/login/",
            {"identifier": "AYESHA@example.COM", "password": "StrongPassword123!"},
            format="json",
        )
        self.assertEqual(login_email_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(login_email_resp.json()["user"]["email"], "ayesha@example.com")

        # Login by phone (with formatting)
        login_phone_resp = self.client.post(
            "/api/v1/auth/login/",
            {"identifier": "+880 1711-223344", "password": "StrongPassword123!"},
            format="json",
        )
        self.assertEqual(login_phone_resp.status_code, status.HTTP_200_OK)
        tokens = login_phone_resp.json()["tokens"]

        # Token refresh
        refresh_resp = self.client.post(
            "/api/v1/auth/token/refresh/",
            {"refresh": tokens["refresh"]},
            format="json",
        )
        self.assertEqual(refresh_resp.status_code, status.HTTP_200_OK)
        self.assertIn("access", refresh_resp.json())

        # GET & PATCH /auth/me/
        self._auth(refresh_resp.json()["access"])
        me_resp = self.client.get("/api/v1/auth/me/")
        self.assertEqual(me_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(me_resp.json()["preferred_language"], "bn")

        patch_resp = self.client.patch(
            "/api/v1/auth/me/",
            {"full_name": "Ayesha R. Khan", "fcm_token": "fcm_device_token_123"},
            format="json",
        )
        self.assertEqual(patch_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(patch_resp.json()["full_name"], "Ayesha R. Khan")
        self.assertEqual(patch_resp.json()["fcm_token"], "fcm_device_token_123")

    def test_2_select_role_rejects_privileged_roles(self):
        reg = self.client.post(
            "/api/v1/auth/register/",
            {
                "full_name": "Security Check User",
                "email": "sec@example.com",
                "password": "StrongPassword123!",
            },
            format="json",
        )
        self._auth(reg.json()["tokens"]["access"])

        for forbidden_role in ("super_admin", "manager", "unassigned", "admin"):
            resp = self.client.post(
                "/api/v1/onboarding/select-role/",
                {"role": forbidden_role},
                format="json",
            )
            self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)

        user = User.objects.get(email="sec@example.com")
        self.assertEqual(user.role, User.Role.UNASSIGNED)
        self.assertEqual(user.onboarding_step, User.OnboardingStep.REGISTERED)

    def test_3_patient_onboarding_flow_and_patient_crud(self):
        reg = self.client.post(
            "/api/v1/auth/register/",
            {
                "full_name": "Farhan Ahmed",
                "email": "farhan@example.com",
                "password": "StrongPassword123!",
            },
            format="json",
        )
        self._auth(reg.json()["tokens"]["access"])

        # Role selection -> patient_family
        role_resp = self.client.post(
            "/api/v1/onboarding/select-role/",
            {"role": "patient_family"},
            format="json",
        )
        self.assertEqual(role_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(role_resp.json()["role"], "patient_family")
        self.assertEqual(role_resp.json()["onboarding_step"], "role_selected")
        self.assertEqual(role_resp.json()["next_route"], "patient_setup")

        # Companion setup should be forbidden for patient_family
        comp_forbidden = self.client.get("/api/v1/onboarding/companion-setup/")
        self.assertEqual(comp_forbidden.status_code, status.HTTP_403_FORBIDDEN)

        # Patient onboarding setup -> completed
        setup_resp = self.client.post(
            "/api/v1/onboarding/patient-setup/",
            {
                "full_name": "Hasina Begum",
                "age": 68,
                "gender": "female",
                "phone": "+8801711000111",
                "relationship": "Mother",
                "area": "Dhanmondi",
                "address": "House 10, Road 7A, Dhanmondi, Dhaka",
                "mobility_notes": "Needs wheelchair support at hospital entrance",
                "medical_notes": "Diabetic, carries insulin pen",
            },
            format="json",
        )
        self.assertEqual(setup_resp.status_code, status.HTTP_201_CREATED)
        setup_data = setup_resp.json()
        self.assertEqual(setup_data["user"]["onboarding_step"], "completed")
        self.assertEqual(setup_data["user"]["next_route"], "home")
        self.assertEqual(setup_data["user"]["patients_count"], 1)
        self.assertTrue(setup_data["patient"]["is_default"])
        first_patient_id = setup_data["patient"]["id"]

        # Create second patient with is_default=True -> unsets default on first
        create_resp = self.client.post(
            "/api/v1/patients/",
            {
                "full_name": "Kamal Ahmed",
                "age": 72,
                "gender": "male",
                "phone": "+8801711000222",
                "relationship": "Father",
                "area": "Mirpur",
                "address": "Block C, Mirpur 10, Dhaka",
                "is_default": True,
            },
            format="json",
        )
        self.assertEqual(create_resp.status_code, status.HTTP_201_CREATED)
        second_patient_id = create_resp.json()["id"]
        self.assertTrue(create_resp.json()["is_default"])
        self.assertFalse(PatientProfile.objects.get(pk=first_patient_id).is_default)

        # List, retrieve, patch
        list_resp = self.client.get("/api/v1/patients/")
        self.assertEqual(list_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(len(list_resp.json()), 2)

        detail_resp = self.client.get(f"/api/v1/patients/{first_patient_id}/")
        self.assertEqual(detail_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(detail_resp.json()["full_name"], "Hasina Begum")

        patch_resp = self.client.patch(
            f"/api/v1/patients/{first_patient_id}/",
            {"area": "Uttara", "is_default": True},
            format="json",
        )
        self.assertEqual(patch_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(patch_resp.json()["area"], "Uttara")
        self.assertTrue(patch_resp.json()["is_default"])
        self.assertFalse(PatientProfile.objects.get(pk=second_patient_id).is_default)

        # Another user cannot see or modify Farhan's patients
        other_reg = self.client.post(
            "/api/v1/auth/register/",
            {
                "full_name": "Other Family",
                "email": "other@example.com",
                "password": "StrongPassword123!",
            },
            format="json",
        )
        self._auth(other_reg.json()["tokens"]["access"])
        self.assertEqual(len(self.client.get("/api/v1/patients/").json()), 0)
        self.assertEqual(
            self.client.get(f"/api/v1/patients/{first_patient_id}/").status_code,
            status.HTTP_404_NOT_FOUND,
        )

        # Switch back to Farhan and delete second patient
        self._auth(reg.json()["tokens"]["access"])
        del_resp = self.client.delete(f"/api/v1/patients/{second_patient_id}/")
        self.assertEqual(del_resp.status_code, status.HTTP_204_NO_CONTENT)
        self.assertEqual(PatientProfile.objects.filter(family_user__email="farhan@example.com").count(), 1)

    def test_4_companion_onboarding_progressive_save_submit_reject_resubmit(self):
        reg = self.client.post(
            "/api/v1/auth/register/",
            {
                "full_name": "Sadia Akter",
                "email": "sadia@example.com",
                "password": "StrongPassword123!",
            },
            format="json",
        )
        self._auth(reg.json()["tokens"]["access"])

        # Select role -> companion
        role_resp = self.client.post(
            "/api/v1/onboarding/select-role/",
            {"role": "companion"},
            format="json",
        )
        self.assertEqual(role_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(role_resp.json()["next_route"], "companion_setup")
        self.assertEqual(role_resp.json()["companion_status"]["approval_status"], "pending")

        # Patient setup forbidden for companion
        patient_forbidden = self.client.post(
            "/api/v1/onboarding/patient-setup/",
            {"full_name": "Test"},
            format="json",
        )
        self.assertEqual(patient_forbidden.status_code, status.HTTP_403_FORBIDDEN)

        # Premature submit fails with field-level 400 errors
        early_submit = self.client.post("/api/v1/onboarding/companion-submit/")
        self.assertEqual(early_submit.status_code, status.HTTP_400_BAD_REQUEST)
        for field in (
            "nid_number",
            "date_of_birth",
            "gender",
            "permanent_address",
            "emergency_contact_name",
            "emergency_contact_phone",
            "nid_front_file",
            "nid_back_file",
            "photo_file",
            "available_days",
            "accessible_areas",
        ):
            self.assertIn(field, early_submit.json())

        # Step 1 & 3 progressive JSON save with PostGIS lat/lng
        json_patch = self.client.patch(
            "/api/v1/onboarding/companion-setup/",
            {
                "nid_number": "1998269123456",
                "date_of_birth": "1998-05-14",
                "gender": "female",
                "permanent_address": "Road 12, Dhanmondi, Dhaka",
                "emergency_contact_name": "Nasrin Akter",
                "emergency_contact_phone": "+8801711999888",
                "available_days": ["sat", "sun", "mon", "wed"],
                "available_time_start": "08:00:00",
                "available_time_end": "18:00:00",
                "accessible_areas": ["Dhanmondi", "Mirpur", "Banani"],
                "base_lat": 23.7549,
                "base_lng": 90.3742,
            },
            format="json",
        )
        self.assertEqual(json_patch.status_code, status.HTTP_200_OK)
        self.assertAlmostEqual(json_patch.json()["base_lat"], 23.7549, places=4)
        self.assertAlmostEqual(json_patch.json()["base_lng"], 90.3742, places=4)

        profile = CompanionProfile.objects.get(user__email="sadia@example.com")
        self.assertIsNotNone(profile.base_location)
        self.assertAlmostEqual(profile.base_location.x, 90.3742, places=4)
        self.assertAlmostEqual(profile.base_location.y, 23.7549, places=4)

        # Step 2 multipart document uploads
        multipart_patch = self.client.patch(
            "/api/v1/onboarding/companion-setup/",
            {
                "nid_front_file": make_test_image("nid_front.png"),
                "nid_back_file": make_test_image("nid_back.png"),
                "photo_file": make_test_image("photo.png"),
            },
            format="multipart",
        )
        self.assertEqual(multipart_patch.status_code, status.HTTP_200_OK)
        self.assertTrue(multipart_patch.json()["nid_front_file"])
        self.assertTrue(multipart_patch.json()["nid_back_file"])
        self.assertTrue(multipart_patch.json()["photo_file"])

        # Submit for approval -> pending_approval
        submit_resp = self.client.post("/api/v1/onboarding/companion-submit/")
        self.assertEqual(submit_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(submit_resp.json()["user"]["onboarding_step"], "pending_approval")
        self.assertEqual(submit_resp.json()["user"]["next_route"], "pending_approval")
        self.assertEqual(submit_resp.json()["companion"]["approval_status"], "pending")
        self.assertEqual(
            AuditLog.objects.filter(
                action="companion_submitted_for_approval",
                target_id=str(profile.id),
            ).count(),
            1,
        )

        # Simulate manager rejection
        profile.refresh_from_db()
        profile.approval_status = CompanionProfile.ApprovalStatus.REJECTED
        profile.rejection_reason = "NID front image was blurry. Please re-upload."
        profile.save()
        profile.user.onboarding_step = User.OnboardingStep.REJECTED
        profile.user.save()

        status_resp = self.client.get("/api/v1/onboarding/status/")
        self.assertEqual(status_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(status_resp.json()["onboarding_step"], "rejected")
        self.assertEqual(status_resp.json()["next_route"], "rejected")
        self.assertEqual(status_resp.json()["approval_status"], "rejected")
        self.assertIn("blurry", status_resp.json()["rejection_reason"])

        # Re-upload clearer NID front and resubmit
        reupload = self.client.patch(
            "/api/v1/onboarding/companion-setup/",
            {"nid_front_file": make_test_image("nid_front_clear.png")},
            format="multipart",
        )
        self.assertEqual(reupload.status_code, status.HTTP_200_OK)

        resubmit_resp = self.client.post("/api/v1/onboarding/companion-submit/")
        self.assertEqual(resubmit_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(resubmit_resp.json()["user"]["onboarding_step"], "pending_approval")
        self.assertEqual(resubmit_resp.json()["companion"]["approval_status"], "pending")
        self.assertEqual(resubmit_resp.json()["companion"]["rejection_reason"], "")
        self.assertEqual(
            AuditLog.objects.filter(
                action="companion_submitted_for_approval",
                target_id=str(profile.id),
            ).count(),
            2,
        )

    def test_5_soft_delete_blocks_subsequent_login(self):
        reg = self.client.post(
            "/api/v1/auth/register/",
            {
                "full_name": "Delete Me User",
                "email": "delete.me@example.com",
                "password": "StrongPassword123!",
            },
            format="json",
        )
        access = reg.json()["tokens"]["access"]
        self._auth(access)

        delete_resp = self.client.delete("/api/v1/auth/me/")
        self.assertEqual(delete_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(delete_resp.json()["detail"], "Account deleted successfully.")

        user = User.objects.get(email="delete.me@example.com")
        self.assertFalse(user.is_active)
        self.assertIsNotNone(user.deleted_at)
        self.assertTrue(
            AuditLog.objects.filter(
                action="account_deleted",
                target_id=str(user.id),
            ).exists()
        )

        # Existing token rejected
        me_after_delete = self.client.get("/api/v1/auth/me/")
        self.assertEqual(me_after_delete.status_code, status.HTTP_401_UNAUTHORIZED)

        # Subsequent login rejected with 401
        self.client.credentials()
        login_after_delete = self.client.post(
            "/api/v1/auth/login/",
            {"identifier": "delete.me@example.com", "password": "StrongPassword123!"},
            format="json",
        )
        self.assertEqual(login_after_delete.status_code, status.HTTP_401_UNAUTHORIZED)
