from datetime import time
from decimal import Decimal

from django.contrib.gis.geos import Point
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.bookings.models import ServicePackage
from apps.companions.models import CompanionProfile


class Command(BaseCommand):
    help = "Idempotently seed local development data for Carely."

    @transaction.atomic
    def handle(self, *args, **options):
        now = timezone.now()

        # 1. Super Admin
        super_admin, created = User.objects.get_or_create(
            email="superadmin@carely.local",
            defaults={
                "full_name": "Carely Super Admin",
                "phone": "+8801700000001",
                "role": User.Role.SUPER_ADMIN,
                "onboarding_step": User.OnboardingStep.COMPLETED,
                "is_staff": True,
                "is_superuser": True,
                "is_active": True,
            },
        )
        if created:
            super_admin.set_password("CarelyAdmin123!")
            super_admin.save(update_fields=["password"])
            self.stdout.write(self.style.SUCCESS("Created Super Admin: superadmin@carely.local"))
        else:
            self.stdout.write("Super Admin already exists: superadmin@carely.local")

        # 2. Manager
        manager, created = User.objects.get_or_create(
            email="manager@carely.local",
            defaults={
                "full_name": "Carely Operations Manager",
                "phone": "+8801700000002",
                "role": User.Role.MANAGER,
                "onboarding_step": User.OnboardingStep.COMPLETED,
                "created_by": super_admin,
                "is_staff": True,
                "is_superuser": False,
                "is_active": True,
            },
        )
        if created:
            manager.set_password("CarelyManager123!")
            manager.save(update_fields=["password"])
            self.stdout.write(self.style.SUCCESS("Created Manager: manager@carely.local"))
        else:
            self.stdout.write("Manager already exists: manager@carely.local")

        # 3. Verified Dhaka Companions
        companions_data = [
            {
                "email": "companion.mirpur@carely.local",
                "full_name": "Tariqul Islam",
                "phone": "+8801700000101",
                "gender": CompanionProfile.Gender.MALE,
                "nid_number": "1995269100001",
                "permanent_address": "House 12, Road 4, Mirpur 10, Dhaka",
                "emergency_contact_name": "Kamrul Islam",
                "emergency_contact_phone": "+8801700000201",
                "accessible_areas": ["Mirpur", "Pallabi", "Kazipara", "Agargaon"],
                "point": Point(90.3686, 23.8069, srid=4326),
                "average_rating": Decimal("4.90"),
                "total_trips": 24,
                "completion_rate": Decimal("98.50"),
            },
            {
                "email": "companion.dhanmondi@carely.local",
                "full_name": "Nusrat Jahan",
                "phone": "+8801700000102",
                "gender": CompanionProfile.Gender.FEMALE,
                "nid_number": "1996269100002",
                "permanent_address": "Flat 5B, Road 27, Dhanmondi, Dhaka",
                "emergency_contact_name": "Farhana Jahan",
                "emergency_contact_phone": "+8801700000202",
                "accessible_areas": ["Dhanmondi", "Mohammadpur", "Lalmatia", "Panthapath"],
                "point": Point(90.3742, 23.7549, srid=4326),
                "average_rating": Decimal("4.95"),
                "total_trips": 31,
                "completion_rate": Decimal("100.00"),
            },
            {
                "email": "companion.uttara@carely.local",
                "full_name": "Mahmudul Hasan",
                "phone": "+8801700000103",
                "gender": CompanionProfile.Gender.MALE,
                "nid_number": "1994269100003",
                "permanent_address": "House 18, Road 9, Sector 7, Uttara, Dhaka",
                "emergency_contact_name": "Rafiqul Hasan",
                "emergency_contact_phone": "+8801700000203",
                "accessible_areas": ["Uttara", "Airport", "Khilkhet", "Nikunja"],
                "point": Point(90.3995, 23.8728, srid=4326),
                "average_rating": Decimal("4.85"),
                "total_trips": 18,
                "completion_rate": Decimal("96.00"),
            },
        ]

        for entry in companions_data:
            comp_user, user_created = User.objects.get_or_create(
                email=entry["email"],
                defaults={
                    "full_name": entry["full_name"],
                    "phone": entry["phone"],
                    "role": User.Role.COMPANION,
                    "onboarding_step": User.OnboardingStep.COMPLETED,
                    "is_active": True,
                },
            )
            if user_created:
                comp_user.set_password("CarelyCompanion123!")
                comp_user.save(update_fields=["password"])

            profile, profile_created = CompanionProfile.objects.update_or_create(
                user=comp_user,
                defaults={
                    "nid_number": entry["nid_number"],
                    "gender": entry["gender"],
                    "permanent_address": entry["permanent_address"],
                    "emergency_contact_name": entry["emergency_contact_name"],
                    "emergency_contact_phone": entry["emergency_contact_phone"],
                    "available_days": ["sat", "sun", "mon", "tue", "wed", "thu"],
                    "available_time_start": time(8, 0),
                    "available_time_end": time(20, 0),
                    "accessible_areas": entry["accessible_areas"],
                    "base_location": entry["point"],
                    "last_known_location": entry["point"],
                    "is_online": True,
                    "approval_status": CompanionProfile.ApprovalStatus.APPROVED,
                    "approved_by": manager,
                    "approved_at": now,
                    "average_rating": entry["average_rating"],
                    "total_trips": entry["total_trips"],
                    "completion_rate": entry["completion_rate"],
                },
            )
            status_label = "Created" if profile_created else "Updated"
            self.stdout.write(
                self.style.SUCCESS(
                    f"{status_label} verified companion: {comp_user.full_name} ({entry['email']})"
                )
            )

        # 4. Sample Medical Companion Service Packages
        packages_data = [
            {
                "slug": "standard-hospital-visit-4h",
                "name": "Standard Hospital Visit (4 Hours)",
                "service_type": ServicePackage.ServiceType.MEDICAL_COMPANION,
                "description": (
                    "Dedicated non-clinical medical companion for a 4-hour hospital "
                    "appointment including pickup assistance, queue support, and safe return."
                ),
                "price_bdt": Decimal("1200.00"),
                "duration_hours": 4,
                "is_active": True,
            },
            {
                "slug": "extended-hospital-companion-8h",
                "name": "Extended Hospital Companion (8 Hours)",
                "service_type": ServicePackage.ServiceType.MEDICAL_COMPANION,
                "description": (
                    "Full-day non-clinical companion support for multi-department "
                    "diagnostics, consultations, and pharmacy collection."
                ),
                "price_bdt": Decimal("2200.00"),
                "duration_hours": 8,
                "is_active": True,
            },
        ]

        for pkg in packages_data:
            obj, pkg_created = ServicePackage.objects.update_or_create(
                slug=pkg["slug"],
                defaults={
                    "name": pkg["name"],
                    "service_type": pkg["service_type"],
                    "description": pkg["description"],
                    "price_bdt": pkg["price_bdt"],
                    "duration_hours": pkg["duration_hours"],
                    "is_active": pkg["is_active"],
                },
            )
            status_label = "Created" if pkg_created else "Updated"
            self.stdout.write(
                self.style.SUCCESS(f"{status_label} service package: {obj.name}")
            )

        self.stdout.write(self.style.SUCCESS("Carely dev seeding completed successfully."))
