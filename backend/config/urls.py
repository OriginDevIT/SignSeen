from django.conf import settings
from django.conf.urls.static import static
from django.urls import include, path

urlpatterns = [
    path("api/", include("apps.core.urls")),
    path("api/auth/", include("apps.accounts.urls")),
    path("api/auth/webhooks/", include("apps.webhooks.urls")),
    path("api/billing/", include("apps.billing.urls")),
    path("api/", include("apps.signing.urls")),
    path("api/v1/", include("apps.publicapi.urls")),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
