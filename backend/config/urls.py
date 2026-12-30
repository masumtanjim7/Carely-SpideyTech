from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from config.views import HealthCheckView

admin.site.site_header = "Carely Operations Admin"
admin.site.site_title = "Carely Admin"
admin.site.index_title = "Carely — Healthcare, made easier."

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
    path("api/v1/health/", HealthCheckView.as_view(), name="health-check"),
    path("api/v1/auth/", include("apps.accounts.auth_urls")),
    path("api/v1/onboarding/", include("apps.accounts.onboarding_urls")),
    path("api/v1/patients/", include("apps.patients.urls")),
    path("api/v1/bookings/", include("apps.bookings.urls")),
    path("api/v1/dispatch/", include("apps.bookings.dispatch_urls")),
    path("api/v1/companion/", include("apps.companions.urls")),
    path("api/v1/calls/", include("apps.bookings.call_urls")),
    path("api/v1/medicine/", include("apps.medicine.urls")),
    path("api/v1/payments/", include("apps.operations.payment_urls")),
    path("api/v1/support/", include("apps.operations.support_urls")),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
