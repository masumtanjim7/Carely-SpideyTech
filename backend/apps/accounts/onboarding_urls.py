from django.urls import path

from apps.accounts.views import (
    CompanionSetupView,
    CompanionSubmitView,
    OnboardingStatusView,
    PatientSetupView,
    SelectRoleView,
)

urlpatterns = [
    path("status/", OnboardingStatusView.as_view(), name="onboarding-status"),
    path("select-role/", SelectRoleView.as_view(), name="onboarding-select-role"),
    path("patient-setup/", PatientSetupView.as_view(), name="onboarding-patient-setup"),
    path("companion-setup/", CompanionSetupView.as_view(), name="onboarding-companion-setup"),
    path("companion-submit/", CompanionSubmitView.as_view(), name="onboarding-companion-submit"),
]
