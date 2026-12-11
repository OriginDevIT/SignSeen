from django.urls import include, path

# Stored files are served only by the authorized API endpoints
# (#308) - there is no public media route in any mode, DEBUG
# included.
urlpatterns = [
    path("api/", include("apps.core.urls")),
    path("api/auth/", include("apps.accounts.urls")),
    path("api/auth/webhooks/", include("apps.webhooks.urls")),
    path("api/billing/", include("apps.billing.urls")),
    path("api/", include("apps.signing.urls")),
    path("api/v1/", include("apps.publicapi.urls")),
]
