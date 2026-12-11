from django.urls import path

from . import views

urlpatterns = [
    path("", views.webhooks, name="webhook-list"),
    path(
        "<uuid:endpoint_id>/",
        views.webhook_detail,
        name="webhook-detail",
    ),
    path(
        "<uuid:endpoint_id>/rotate/",
        views.webhook_rotate,
        name="webhook-rotate",
    ),
    path(
        "<uuid:endpoint_id>/deliveries/",
        views.webhook_deliveries,
        name="webhook-deliveries",
    ),
]
