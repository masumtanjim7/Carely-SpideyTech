import io
import json
import shutil
import tempfile
from datetime import timedelta
from decimal import Decimal

import jwt
from django.contrib.gis.geos import Point
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone
from PIL import Image
from rest_framework import status
from rest_framework.test import APITestCase

from apps.accounts.models import User
from apps.accounts.serializers import get_tokens_for_user
from apps.bookings.models import Booking, CallSession
from apps.companions.models import CompanionProfile
from apps.medicine.models import MedicineOrder
from apps.operations.models import AuditLog, Payment, SupportTicket
from apps.patients.models import PatientProfile


def make_test_file(name="rx.png") -> SimpleUploadedFile:
    buf = io.BytesIO()
    img = Image.new("RGB", (20, 20), color=(20, 140, 100))
    img.save(buf, format="PNG")
    buf.seek(0)
    return SimpleUploadedFile(name, buf.read(), content_type="image/png")


class CarelyRealtimeMedicinePaymentsSupportTests(APITestCase):
    def setUp(self):
        self.temp_media = tempfile.mkdtemp(prefix="carely_step5_media_")
        self.media_override = override_settings(MEDIA_ROOT=self.temp_media)
        self.media_override.enable()

        self.now = timezone.now()

        self.manager = User.objects.create_user(
            email="ops.manager@carely.test",
            password="Password123!",
            full_name="Carely Ops Manager",
            role=User.Role.MANAGER,
            onboarding_step=User.OnboardingStep.COMPLETED,
            is_staff=True,
        )

        self.family_user = User.objects.create_user(
            email="family.step5@carely.test",
            password="Password123!",
            full_name="Tanvir Hasan",
            phone="+8801722222222",
            role=User.Role.PATIENT_FAMILY,
            onboarding_step=User.OnboardingStep.COMPLETED,
        )
        self.patient = PatientProfile.objects.create(
            family_user=self.family_user,
            full_name="Rehana Hasan",
            age=70,
            gender=PatientProfile.Gender.FEMALE,
            phone="+8801722222223",
            relationship="Mother",
            area="Dhanmondi",
            address="Road 27, Dhanmondi, Dhaka",
            is_default=True,
        )

        self.companion_user = User.objects.create_user(
            email="companion.step5@carely.test",
            password="Password123!",
            full_name="Sabbir Ahmed",
            phone="+8801733333333",
            role=User.Role.COMPANION,
            onboarding_step=User.OnboardingStep.COMPLETED,
        )
        self.companion = CompanionProfile.objects.create(
            user=self.companion_user,
            gender=CompanionProfile.Gender.MALE,
            base_location=Point(90.3742, 23.7549, srid=4326),
            last_known_location=Point(90.3742, 23.7549, srid=4326),
            is_online=True,
            approval_status=CompanionProfile.ApprovalStatus.APPROVED,
            approved_by=self.manager,
            approved_at=self.now,
            average_rating=Decimal("5.00"),
        )

        self.booking = Booking.objects.create(
            family_user=self.family_user,
            patient=self.patient,
            companion=self.companion,
            assigned_by=self.manager,
            pickup_address="Road 27, Dhanmondi, Dhaka",
            pickup_area="Dhanmondi",
            pickup_point=Point(90.3742, 23.7549, srid=4326),
            destination_hospital="Square Hospital, Panthapath",
            scheduled_at=self.now,
            estimated_end_at=self.now + timedelta(hours=4),
            non_clinical_consent_accepted=True,
            status=Booking.Status.ON_THE_WAY,
            trip_started_at=self.now,
            auto_stop_at=self.now + timedelta(hours=8),
        )

    def tearDown(self):
        self.media_override.disable()
        shutil.rmtree(self.temp_media, ignore_errors=True)

    def _auth_as(self, user):
        token = get_tokens_for_user(user)["access"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")

    def test_1_live_gps_tracking_history_and_8h_auto_stop_expiry(self):
        # Emit two GPS updates as assigned companion
        self._auth_as(self.companion_user)
        p1 = self.client.post(
            f"/api/v1/bookings/{self.booking.id}/location/",
            {"lat": 23.7550, "lng": 90.3750, "heading": 90.0, "speed": 6.5},
            format="json",
        )
        self.assertEqual(p1.status_code, status.HTTP_200_OK)
        self.assertAlmostEqual(p1.json()["lat"], 23.7550, places=4)

        p2 = self.client.post(
            f"/api/v1/bookings/{self.booking.id}/location/",
            {"lat": 23.7535, "lng": 90.3800, "heading": 110.0, "speed": 8.2},
            format="json",
        )
        self.assertEqual(p2.status_code, status.HTTP_200_OK)
        self.companion.refresh_from_db()
        self.assertAlmostEqual(self.companion.last_known_location.y, 23.7535, places=4)

        # Family user polls latest location + history (oldest-to-newest)
        self._auth_as(self.family_user)
        get_resp = self.client.get(
            f"/api/v1/bookings/{self.booking.id}/location/?include_history=true"
        )
        self.assertEqual(get_resp.status_code, status.HTTP_200_OK)
        body = get_resp.json()
        self.assertAlmostEqual(body["live_location"]["lat"], 23.7535, places=4)
        self.assertEqual(len(body["history"]), 2)
        self.assertAlmostEqual(body["history"][0]["lat"], 23.7550, places=4)
        self.assertAlmostEqual(body["history"][1]["lat"], 23.7535, places=4)

        # Enforce 8-hour auto_stop_at expiry
        self.booking.auto_stop_at = timezone.now() - timedelta(minutes=1)
        self.booking.save(update_fields=["auto_stop_at"])

        self._auth_as(self.companion_user)
        expired_resp = self.client.post(
            f"/api/v1/bookings/{self.booking.id}/location/",
            {"lat": 23.7530, "lng": 90.3816},
            format="json",
        )
        self.assertEqual(expired_resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("8 hours", expired_resp.json()["detail"])

    def test_2_call_session_lifecycle_mock_and_live_jwt_modes(self):
        # Mock mode (default empty LiveKit settings)
        self._auth_as(self.family_user)
        init_resp = self.client.post(
            "/api/v1/calls/initiate/",
            {"booking": str(self.booking.id), "call_type": "audio"},
            format="json",
        )
        self.assertEqual(init_resp.status_code, status.HTTP_201_CREATED)
        init_data = init_resp.json()
        self.assertEqual(init_data["session"]["status"], "ringing")
        self.assertEqual(init_data["session"]["receiver"], str(self.companion_user.id))
        self.assertEqual(init_data["livekit"]["mode"], "mock")
        self.assertIsNone(init_data["livekit"]["token"])
        self.assertTrue(init_data["livekit"]["fallback_message"])

        session_id = init_data["session"]["id"]

        # Caller cannot answer their own call
        self.assertEqual(
            self.client.post(f"/api/v1/calls/{session_id}/answer/").status_code,
            status.HTTP_403_FORBIDDEN,
        )

        # Receiver answers in live HS256 JWT mode
        with override_settings(
            LIVEKIT_URL="wss://carely.livekit.cloud",
            LIVEKIT_API_KEY="APIkey123",
            LIVEKIT_API_SECRET="super-secret-livekit-signing-key-32bytes!",
        ):
            self._auth_as(self.companion_user)
            ans_resp = self.client.post(f"/api/v1/calls/{session_id}/answer/")
            self.assertEqual(ans_resp.status_code, status.HTTP_200_OK)
            ans_data = ans_resp.json()
            self.assertEqual(ans_data["session"]["status"], "answered")
            self.assertEqual(ans_data["livekit"]["mode"], "live")
            self.assertEqual(
                ans_data["livekit"]["livekit_url"], "wss://carely.livekit.cloud"
            )
            decoded = jwt.decode(
                ans_data["livekit"]["token"],
                "super-secret-livekit-signing-key-32bytes!",
                algorithms=["HS256"],
            )
            self.assertEqual(decoded["iss"], "APIkey123")
            self.assertEqual(decoded["sub"], str(self.companion_user.id))
            self.assertEqual(decoded["video"]["room"], ans_data["session"]["room_name"])
            self.assertTrue(decoded["video"]["roomJoin"])

        # Backdate started_at by 95 seconds to verify duration calculation
        CallSession.objects.filter(pk=session_id).update(
            started_at=timezone.now() - timedelta(seconds=95)
        )

        end_resp = self.client.post(
            f"/api/v1/calls/{session_id}/end/",
            {"end_reason": "ended"},
            format="json",
        )
        self.assertEqual(end_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(end_resp.json()["status"], "ended")
        self.assertGreaterEqual(end_resp.json()["duration_seconds"], 90)

        # Booking call history accessible by family user
        self._auth_as(self.family_user)
        hist_resp = self.client.get(f"/api/v1/bookings/{self.booking.id}/calls/")
        self.assertEqual(hist_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(len(hist_resp.json()), 1)

    def test_3_medicine_order_upload_items_quote_and_cancel(self):
        self._auth_as(self.family_user)

        # Missing prescription, notes, and items -> 400
        bad_order = self.client.post(
            "/api/v1/medicine/orders/",
            {
                "delivery_address": "Road 27, Dhanmondi, Dhaka",
                "delivery_area": "Dhanmondi",
            },
            format="json",
        )
        self.assertEqual(bad_order.status_code, status.HTTP_400_BAD_REQUEST)

        # Create multipart order with prescription + items JSON + coords
        create_resp = self.client.post(
            "/api/v1/medicine/orders/",
            {
                "patient": str(self.patient.id),
                "prescription_file": make_test_file("rx_sheet.png"),
                "medicine_notes": "Deliver before 7 PM",
                "delivery_address": "Road 27, Dhanmondi, Dhaka",
                "delivery_area": "Dhanmondi",
                "delivery_lat": 23.7549,
                "delivery_lng": 90.3742,
                "items": json.dumps(
                    [
                        {"medicine_name": "Napa 500mg", "quantity": 2},
                        {"medicine_name": "Seclo 20mg", "quantity": 1},
                    ]
                ),
            },
            format="multipart",
        )
        self.assertEqual(create_resp.status_code, status.HTTP_201_CREATED)
        order_data = create_resp.json()
        self.assertEqual(order_data["status"], "prescription_review")
        self.assertEqual(len(order_data["items"]), 2)
        self.assertAlmostEqual(order_data["delivery_lat"], 23.7549, places=4)

        order_id = order_data["id"]
        first_item_id = order_data["items"][0]["id"]

        # Manager lists and quotes the order + item unit price
        self._auth_as(self.manager)
        dispatch_list = self.client.get(
            "/api/v1/dispatch/medicine-orders/?status=prescription_review&delivery_area=Dhanmondi"
        )
        self.assertEqual(dispatch_list.status_code, status.HTTP_200_OK)
        self.assertEqual(len(dispatch_list.json()), 1)

        quote_resp = self.client.patch(
            f"/api/v1/dispatch/medicine-orders/{order_id}/quote/",
            {
                "quoted_amount_bdt": "450.00",
                "pharmacy_partner_note": "Confirmed stock at Lazz Pharma Dhanmondi.",
                "status": "confirmed",
                "items": [{"id": first_item_id, "unit_price_bdt": "25.00"}],
            },
            format="json",
        )
        self.assertEqual(quote_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(quote_resp.json()["status"], "confirmed")
        self.assertEqual(quote_resp.json()["quoted_amount_bdt"], "450.00")
        self.assertTrue(
            AuditLog.objects.filter(
                action="medicine_order_quoted", target_id=order_id
            ).exists()
        )

        # Owner cancels order
        self._auth_as(self.family_user)
        cancel_resp = self.client.post(f"/api/v1/medicine/orders/{order_id}/cancel/")
        self.assertEqual(cancel_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(cancel_resp.json()["status"], "cancelled")

    def test_4_manual_bkash_payment_dedup_and_manager_verify(self):
        self._auth_as(self.family_user)

        # Submit manual bKash payment -> status=submitted
        pay_resp = self.client.post(
            "/api/v1/payments/",
            {
                "booking": str(self.booking.id),
                "method": "bkash_manual",
                "amount_bdt": "1200.00",
                "trx_id": "bk99x88y77",
                "sender_number": "01722222222",
            },
            format="json",
        )
        self.assertEqual(pay_resp.status_code, status.HTTP_201_CREATED)
        pay_data = pay_resp.json()
        self.assertEqual(pay_data["status"], "submitted")
        self.assertEqual(pay_data["trx_id"], "BK99X88Y77")
        payment_id = pay_data["id"]

        # Duplicate trx_id (case-insensitive) -> HTTP 400
        dup_resp = self.client.post(
            "/api/v1/payments/",
            {
                "booking": str(self.booking.id),
                "method": "bkash_manual",
                "amount_bdt": "1200.00",
                "trx_id": "BK99X88Y77",
                "sender_number": "01722222222",
            },
            format="json",
        )
        self.assertEqual(dup_resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("trx_id", dup_resp.json())

        # Cash after service -> status=pending
        cash_resp = self.client.post(
            "/api/v1/payments/",
            {
                "booking": str(self.booking.id),
                "method": "cash_after_service",
                "amount_bdt": "500.00",
            },
            format="json",
        )
        self.assertEqual(cash_resp.status_code, status.HTTP_201_CREATED)
        self.assertEqual(cash_resp.json()["status"], "pending")

        # Manager filters and verifies bKash payment
        self._auth_as(self.manager)
        list_resp = self.client.get(
            "/api/v1/dispatch/payments/?status=submitted&method=bkash_manual"
        )
        self.assertEqual(list_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(len(list_resp.json()), 1)

        verify_resp = self.client.post(
            f"/api/v1/dispatch/payments/{payment_id}/verify/",
            {"decision": "verified"},
            format="json",
        )
        self.assertEqual(verify_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(verify_resp.json()["status"], "verified")
        self.assertIsNotNone(verify_resp.json()["verified_at"])
        self.assertTrue(
            AuditLog.objects.filter(
                action="payment_verified", target_id=payment_id
            ).exists()
        )

    def test_5_booking_review_rating_recalc_and_sos_support_resolution(self):
        self._auth_as(self.family_user)

        # Cannot review before booking is completed
        early_review = self.client.post(
            f"/api/v1/bookings/{self.booking.id}/review/",
            {"rating": 4, "comment": "Too early"},
            format="json",
        )
        self.assertEqual(early_review.status_code, status.HTTP_400_BAD_REQUEST)

        # Mark booking completed and submit rating=4
        self.booking.status = Booking.Status.COMPLETED
        self.booking.trip_completed_at = timezone.now()
        self.booking.save(update_fields=["status", "trip_completed_at"])

        rev1 = self.client.post(
            f"/api/v1/bookings/{self.booking.id}/review/",
            {"rating": 4, "comment": "Very punctual and polite."},
            format="json",
        )
        self.assertEqual(rev1.status_code, status.HTTP_201_CREATED)
        self.companion.refresh_from_db()
        self.assertEqual(self.companion.average_rating, Decimal("4.00"))

        # Duplicate review on same booking rejected
        dup_rev = self.client.post(
            f"/api/v1/bookings/{self.booking.id}/review/",
            {"rating": 5},
            format="json",
        )
        self.assertEqual(dup_rev.status_code, status.HTTP_400_BAD_REQUEST)

        # Second completed booking rated 5 -> average_rating becomes 4.50
        booking2 = Booking.objects.create(
            family_user=self.family_user,
            patient=self.patient,
            companion=self.companion,
            pickup_address="Road 27, Dhanmondi, Dhaka",
            pickup_area="Dhanmondi",
            pickup_point=Point(90.3742, 23.7549, srid=4326),
            destination_hospital="United Hospital",
            scheduled_at=self.now - timedelta(days=1),
            estimated_end_at=self.now - timedelta(days=1) + timedelta(hours=4),
            non_clinical_consent_accepted=True,
            status=Booking.Status.COMPLETED,
        )
        rev2 = self.client.post(
            f"/api/v1/bookings/{booking2.id}/review/",
            {"rating": 5, "comment": "Excellent care!"},
            format="json",
        )
        self.assertEqual(rev2.status_code, status.HTTP_201_CREATED)
        self.companion.refresh_from_db()
        self.assertEqual(self.companion.average_rating, Decimal("4.50"))

        # Trigger SOS support ticket -> writes sos_triggered AuditLog
        sos_resp = self.client.post(
            "/api/v1/support/tickets/",
            {
                "booking": str(self.booking.id),
                "ticket_type": "sos",
                "message": "Urgent assistance needed at hospital emergency gate.",
            },
            format="json",
        )
        self.assertEqual(sos_resp.status_code, status.HTTP_201_CREATED)
        ticket_id = sos_resp.json()["id"]
        self.assertEqual(sos_resp.json()["status"], "open")
        self.assertTrue(
            AuditLog.objects.filter(
                action="sos_triggered", target_id=ticket_id
            ).exists()
        )

        # Manager filters SOS tickets and resolves it
        self._auth_as(self.manager)
        sos_list = self.client.get(
            "/api/v1/dispatch/support-tickets/?ticket_type=sos&status=open"
        )
        self.assertEqual(sos_list.status_code, status.HTTP_200_OK)
        self.assertEqual(len(sos_list.json()), 1)

        resolve_resp = self.client.patch(
            f"/api/v1/dispatch/support-tickets/{ticket_id}/",
            {"status": "resolved"},
            format="json",
        )
        self.assertEqual(resolve_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(resolve_resp.json()["status"], "resolved")
        self.assertEqual(resolve_resp.json()["handled_by"], str(self.manager.id))
        self.assertTrue(
            AuditLog.objects.filter(
                action="support_ticket_updated", target_id=ticket_id
            ).exists()
        )
