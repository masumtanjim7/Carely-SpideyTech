from datetime import timedelta
from decimal import Decimal

from django.contrib.gis.geos import Point
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from apps.accounts.models import User
from apps.accounts.serializers import get_tokens_for_user
from apps.bookings.models import Booking, BookingStatusHistory, ServicePackage
from apps.companions.models import CompanionProfile
from apps.operations.models import AuditLog
from apps.patients.models import PatientProfile


class CarelyBookingsMatchingDispatchLifecycleTests(APITestCase):
    def setUp(self):
        self.now = timezone.now()

        # Manager
        self.manager = User.objects.create_user(
            email="manager@carely.test",
            password="Password123!",
            full_name="Ops Manager",
            role=User.Role.MANAGER,
            onboarding_step=User.OnboardingStep.COMPLETED,
            is_staff=True,
        )

        # Patient/Family user + PatientProfile
        self.family_user = User.objects.create_user(
            email="family@carely.test",
            password="Password123!",
            full_name="Nabila Karim",
            phone="+8801711111111",
            role=User.Role.PATIENT_FAMILY,
            onboarding_step=User.OnboardingStep.COMPLETED,
        )
        self.patient = PatientProfile.objects.create(
            family_user=self.family_user,
            full_name="Salma Karim",
            age=66,
            gender=PatientProfile.Gender.FEMALE,
            phone="+8801711111112",
            relationship="Mother",
            area="Mirpur",
            address="House 14, Block C, Mirpur 10, Dhaka",
            is_default=True,
        )

        # Another unrelated family user
        self.other_family = User.objects.create_user(
            email="other.family@carely.test",
            password="Password123!",
            full_name="Other Family",
            role=User.Role.PATIENT_FAMILY,
            onboarding_step=User.OnboardingStep.COMPLETED,
        )

        # Service package
        self.package = ServicePackage.objects.create(
            name="Standard Hospital Visit (4 Hours)",
            slug="standard-visit-4h",
            service_type=ServicePackage.ServiceType.MEDICAL_COMPANION,
            description="4-hour companion support",
            price_bdt=Decimal("1200.00"),
            duration_hours=4,
            is_active=True,
        )

        # 3 Verified Dhaka Companions (Mirpur 10, Dhanmondi 27, Uttara Sector 7)
        self.comp_mirpur = self._create_companion(
            email="mirpur@carely.test",
            full_name="Tariqul Mirpur",
            gender=CompanionProfile.Gender.MALE,
            lng=90.3686,
            lat=23.8069,
            areas=["Mirpur", "Pallabi"],
            rating="4.90",
            completion_rate="98.00",
            total_trips=10,
        )
        self.comp_dhanmondi = self._create_companion(
            email="dhanmondi@carely.test",
            full_name="Nusrat Dhanmondi",
            gender=CompanionProfile.Gender.FEMALE,
            lng=90.3742,
            lat=23.7549,
            areas=["Dhanmondi", "Mohammadpur"],
            rating="4.95",
            completion_rate="100.00",
            total_trips=20,
        )
        self.comp_uttara = self._create_companion(
            email="uttara@carely.test",
            full_name="Mahmudul Uttara",
            gender=CompanionProfile.Gender.MALE,
            lng=90.3995,
            lat=23.8728,
            areas=["Uttara", "Airport"],
            rating="4.85",
            completion_rate="96.00",
            total_trips=5,
        )

        # Unapproved (pending) companion
        self.pending_comp_user = User.objects.create_user(
            email="pending.comp@carely.test",
            password="Password123!",
            full_name="Pending Companion",
            role=User.Role.COMPANION,
            onboarding_step=User.OnboardingStep.PENDING_APPROVAL,
        )
        self.pending_comp = CompanionProfile.objects.create(
            user=self.pending_comp_user,
            gender=CompanionProfile.Gender.MALE,
            base_location=Point(90.3686, 23.8069, srid=4326),
            is_online=True,
            approval_status=CompanionProfile.ApprovalStatus.PENDING,
        )

    def _create_companion(
        self,
        email,
        full_name,
        gender,
        lng,
        lat,
        areas,
        rating="4.90",
        completion_rate="98.00",
        total_trips=0,
        is_online=True,
    ):
        user = User.objects.create_user(
            email=email,
            password="Password123!",
            full_name=full_name,
            role=User.Role.COMPANION,
            onboarding_step=User.OnboardingStep.COMPLETED,
        )
        pt = Point(lng, lat, srid=4326)
        return CompanionProfile.objects.create(
            user=user,
            gender=gender,
            accessible_areas=areas,
            base_location=pt,
            last_known_location=pt,
            is_online=is_online,
            approval_status=CompanionProfile.ApprovalStatus.APPROVED,
            approved_by=self.manager,
            approved_at=self.now,
            average_rating=Decimal(rating),
            completion_rate=Decimal(completion_rate),
            total_trips=total_trips,
        )

    def _auth_as(self, user):
        token = get_tokens_for_user(user)["access"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")

    def _create_booking_via_api(
        self,
        pickup_lat=23.8069,
        pickup_lng=90.3686,
        pickup_area="Mirpur",
        gender_preference="any",
        scheduled_offset_hours=2,
        preferred_companion=None,
    ):
        self._auth_as(self.family_user)
        payload = {
            "patient": str(self.patient.id),
            "package": str(self.package.id),
            "pickup_address": "House 14, Block C, Mirpur 10, Dhaka",
            "pickup_area": pickup_area,
            "pickup_lat": pickup_lat,
            "pickup_lng": pickup_lng,
            "destination_hospital": "Square Hospital, Panthapath",
            "destination_lat": 23.7530,
            "destination_lng": 90.3816,
            "scheduled_at": (self.now + timedelta(hours=scheduled_offset_hours)).isoformat(),
            "gender_preference": gender_preference,
            "non_clinical_consent_accepted": True,
            "notes": "Please arrive 10 minutes early.",
        }
        if preferred_companion is not None:
            payload["preferred_companion"] = str(preferred_companion.id)
        return self.client.post("/api/v1/bookings/", payload, format="json")

    def test_1_patient_booking_creation_consent_and_cancel(self):
        # Packages endpoint is AllowAny
        self.client.credentials()
        pkg_resp = self.client.get("/api/v1/bookings/packages/")
        self.assertEqual(pkg_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(len(pkg_resp.json()), 1)

        # Reject non_clinical_consent_accepted=False
        self._auth_as(self.family_user)
        bad_resp = self.client.post(
            "/api/v1/bookings/",
            {
                "patient": str(self.patient.id),
                "pickup_address": "Mirpur 10, Dhaka",
                "pickup_area": "Mirpur",
                "pickup_lat": 23.8069,
                "pickup_lng": 90.3686,
                "destination_hospital": "Square Hospital",
                "scheduled_at": (self.now + timedelta(hours=3)).isoformat(),
                "non_clinical_consent_accepted": False,
            },
            format="json",
        )
        self.assertEqual(bad_resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("non_clinical_consent_accepted", bad_resp.json())

        # Valid booking creation with PostGIS pin
        ok_resp = self._create_booking_via_api()
        self.assertEqual(ok_resp.status_code, status.HTTP_201_CREATED)
        data = ok_resp.json()
        self.assertEqual(data["status"], "requested")
        self.assertAlmostEqual(data["pickup_lat"], 23.8069, places=4)
        self.assertAlmostEqual(data["pickup_lng"], 90.3686, places=4)
        self.assertAlmostEqual(data["destination_lat"], 23.7530, places=4)
        self.assertEqual(len(data["status_history"]), 1)
        self.assertEqual(data["status_history"][0]["to_status"], "requested")

        booking_id = data["id"]
        # List bookings for family user
        list_resp = self.client.get("/api/v1/bookings/?status=requested")
        self.assertEqual(list_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(len(list_resp.json()), 1)

        # Cancel booking
        cancel_resp = self.client.post(
            f"/api/v1/bookings/{booking_id}/cancel/",
            {"cancellation_reason": "Appointment rescheduled by doctor."},
            format="json",
        )
        self.assertEqual(cancel_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(cancel_resp.json()["status"], "cancelled")
        self.assertTrue(
            AuditLog.objects.filter(
                action="booking_cancelled", target_id=booking_id
            ).exists()
        )

    def test_2_postgis_spatial_ranking_mirpur_beats_dhanmondi_and_uttara(self):
        booking_resp = self._create_booking_via_api(
            pickup_lat=23.8069,
            pickup_lng=90.3686,
            pickup_area="Mirpur",
        )
        self.assertEqual(booking_resp.status_code, status.HTTP_201_CREATED)
        booking_id = booking_resp.json()["id"]

        self._auth_as(self.manager)
        cand_resp = self.client.get(
            f"/api/v1/dispatch/bookings/{booking_id}/candidates/?radius_km=12"
        )
        self.assertEqual(cand_resp.status_code, status.HTTP_200_OK)
        body = cand_resp.json()
        candidates = body["candidates"]

        # Only the 3 approved online companions should appear (pending excluded)
        self.assertEqual(len(candidates), 3)
        self.assertEqual(candidates[0]["companion_id"], str(self.comp_mirpur.id))
        self.assertLess(candidates[0]["distance_km"], 0.1)
        self.assertEqual(candidates[0]["score_breakdown"]["area_bonus"], 5.0)
        self.assertGreater(
            candidates[0]["total_score"], candidates[1]["total_score"]
        )
        self.assertGreater(
            candidates[1]["total_score"], candidates[2]["total_score"]
        )
        # Dhanmondi (~5.8 km) is closer than Uttara (~8.0 km) to Mirpur 10
        self.assertEqual(candidates[1]["companion_id"], str(self.comp_dhanmondi.id))
        self.assertEqual(candidates[2]["companion_id"], str(self.comp_uttara.id))
        self.assertGreater(candidates[1]["distance_km"], 5.0)
        self.assertLess(candidates[1]["distance_km"], 6.5)
        self.assertGreater(candidates[2]["distance_km"], 7.0)
        self.assertLess(candidates[2]["distance_km"], 9.0)

    def test_3_gender_filter_manager_assign_and_409_conflict(self):
        # Booking 1 with female gender preference
        b1_resp = self._create_booking_via_api(
            pickup_lat=23.7549,
            pickup_lng=90.3742,
            pickup_area="Dhanmondi",
            gender_preference="female",
            scheduled_offset_hours=3,
        )
        b1_id = b1_resp.json()["id"]

        self._auth_as(self.manager)
        cand_resp = self.client.get(
            f"/api/v1/dispatch/bookings/{b1_id}/candidates/?radius_km=15"
        )
        self.assertEqual(cand_resp.status_code, status.HTTP_200_OK)
        candidates = cand_resp.json()["candidates"]
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0]["companion_id"], str(self.comp_dhanmondi.id))
        self.assertEqual(candidates[0]["gender"], "female")

        # Assign Dhanmondi companion to Booking 1
        assign_resp = self.client.post(
            f"/api/v1/dispatch/bookings/{b1_id}/assign/",
            {"companion_id": str(self.comp_dhanmondi.id), "note": "Closest female match"},
            format="json",
        )
        self.assertEqual(assign_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(assign_resp.json()["status"], "companion_assigned")
        self.assertEqual(
            assign_resp.json()["companion"]["id"], str(self.comp_dhanmondi.id)
        )
        self.assertTrue(
            AuditLog.objects.filter(
                action="booking_companion_assigned", target_id=b1_id
            ).exists()
        )

        # Booking 2 overlaps Booking 1's window (starts 1 hour later, 4h duration)
        b2_resp = self._create_booking_via_api(
            pickup_lat=23.7549,
            pickup_lng=90.3742,
            pickup_area="Dhanmondi",
            gender_preference="female",
            scheduled_offset_hours=4,
        )
        b2_id = b2_resp.json()["id"]

        self._auth_as(self.manager)
        # Candidate list flags has_time_conflict=True
        cand2_resp = self.client.get(
            f"/api/v1/dispatch/bookings/{b2_id}/candidates/?radius_km=15"
        )
        self.assertEqual(cand2_resp.status_code, status.HTTP_200_OK)
        self.assertTrue(cand2_resp.json()["candidates"][0]["has_time_conflict"])

        # Attempting to assign conflicting companion returns 409 Conflict
        conflict_resp = self.client.post(
            f"/api/v1/dispatch/bookings/{b2_id}/assign/",
            {"companion_id": str(self.comp_dhanmondi.id)},
            format="json",
        )
        self.assertEqual(conflict_resp.status_code, status.HTTP_409_CONFLICT)

    def test_4_companion_availability_decline_reassign_accept_and_full_lifecycle(self):
        # Companion availability toggle + GPS update
        self._auth_as(self.comp_mirpur.user)
        avail_resp = self.client.patch(
            "/api/v1/companion/availability/",
            {"is_online": True, "lat": 23.8080, "lng": 90.3690},
            format="json",
        )
        self.assertEqual(avail_resp.status_code, status.HTTP_200_OK)
        self.assertTrue(avail_resp.json()["is_online"])
        self.assertAlmostEqual(avail_resp.json()["lat"], 23.8080, places=4)
        self.assertAlmostEqual(avail_resp.json()["lng"], 90.3690, places=4)

        # Create booking & Manager assigns Mirpur companion
        b_resp = self._create_booking_via_api()
        booking_id = b_resp.json()["id"]

        self._auth_as(self.manager)
        self.assertEqual(
            self.client.post(
                f"/api/v1/dispatch/bookings/{booking_id}/assign/",
                {"companion_id": str(self.comp_mirpur.id)},
                format="json",
            ).status_code,
            status.HTTP_200_OK,
        )

        # Mirpur companion declines -> reverts to requested & clears companion
        self._auth_as(self.comp_mirpur.user)
        decline_resp = self.client.post(
            f"/api/v1/companion/bookings/{booking_id}/respond/",
            {"decision": "decline", "note": "Personal emergency"},
            format="json",
        )
        self.assertEqual(decline_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(decline_resp.json()["status"], "requested")
        self.assertIsNone(decline_resp.json()["companion"])
        self.assertTrue(
            AuditLog.objects.filter(
                action="companion_declined_booking", target_id=booking_id
            ).exists()
        )

        # Manager sees it in unassigned dispatch filter and reassigns to Uttara companion
        self._auth_as(self.manager)
        unassigned_resp = self.client.get(
            "/api/v1/dispatch/bookings/?unassigned=true&pickup_area=Mirpur"
        )
        self.assertEqual(unassigned_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(len(unassigned_resp.json()), 1)

        self.assertEqual(
            self.client.post(
                f"/api/v1/dispatch/bookings/{booking_id}/assign/",
                {"companion_id": str(self.comp_uttara.id)},
                format="json",
            ).status_code,
            status.HTTP_200_OK,
        )

        # Uttara companion lists bookings and accepts
        self._auth_as(self.comp_uttara.user)
        comp_list = self.client.get("/api/v1/companion/bookings/")
        self.assertEqual(comp_list.status_code, status.HTTP_200_OK)
        self.assertEqual(len(comp_list.json()), 1)

        accept_resp = self.client.post(
            f"/api/v1/companion/bookings/{booking_id}/respond/",
            {"decision": "accept", "note": "Ready for pickup"},
            format="json",
        )
        self.assertEqual(accept_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(accept_resp.json()["status"], "companion_assigned")
        self.assertTrue(
            AuditLog.objects.filter(
                action="companion_accepted_booking", target_id=booking_id
            ).exists()
        )

        # Invalid jump (companion_assigned -> completed) rejected with 400
        bad_jump = self.client.post(
            f"/api/v1/companion/bookings/{booking_id}/status/",
            {"status": "completed"},
            format="json",
        )
        self.assertEqual(bad_jump.status_code, status.HTTP_400_BAD_REQUEST)

        # Full valid lifecycle
        initial_trips = self.comp_uttara.total_trips

        r1 = self.client.post(
            f"/api/v1/companion/bookings/{booking_id}/status/",
            {"status": "on_the_way"},
            format="json",
        )
        self.assertEqual(r1.status_code, status.HTTP_200_OK)
        booking = Booking.objects.get(pk=booking_id)
        self.assertIsNotNone(booking.trip_started_at)
        self.assertIsNotNone(booking.auto_stop_at)
        self.assertEqual(
            booking.auto_stop_at - booking.trip_started_at, timedelta(hours=8)
        )

        for next_status in ("arrived", "in_appointment", "returning", "completed"):
            step_resp = self.client.post(
                f"/api/v1/companion/bookings/{booking_id}/status/",
                {"status": next_status},
                format="json",
            )
            self.assertEqual(step_resp.status_code, status.HTTP_200_OK)
            self.assertEqual(step_resp.json()["status"], next_status)

        booking.refresh_from_db()
        self.comp_uttara.refresh_from_db()
        self.assertIsNotNone(booking.trip_completed_at)
        self.assertEqual(self.comp_uttara.total_trips, initial_trips + 1)
        self.assertGreaterEqual(
            BookingStatusHistory.objects.filter(booking=booking).count(), 9
        )

    def test_5_permission_enforcement(self):
        b_resp = self._create_booking_via_api()
        booking_id = b_resp.json()["id"]

        # Patient cannot access /api/v1/dispatch/
        self._auth_as(self.family_user)
        self.assertEqual(
            self.client.get("/api/v1/dispatch/bookings/").status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.client.get(
                f"/api/v1/dispatch/bookings/{booking_id}/candidates/"
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.client.post(
                f"/api/v1/dispatch/bookings/{booking_id}/assign/",
                {"companion_id": str(self.comp_mirpur.id)},
                format="json",
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )

        # Unrelated family user cannot view booking detail
        self._auth_as(self.other_family)
        self.assertEqual(
            self.client.get(f"/api/v1/bookings/{booking_id}/").status_code,
            status.HTTP_403_FORBIDDEN,
        )

        # Unapproved companion cannot access /api/v1/companion/
        self._auth_as(self.pending_comp_user)
        self.assertEqual(
            self.client.patch(
                "/api/v1/companion/availability/",
                {"is_online": True},
                format="json",
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.client.get("/api/v1/companion/bookings/").status_code,
            status.HTTP_403_FORBIDDEN,
        )
