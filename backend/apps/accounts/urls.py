from django.urls import path

from . import views

urlpatterns = [
    path("signup/", views.signup, name="account-signup"),
    path("login/", views.login, name="account-login"),
    path("google/", views.google_login, name="account-google-login"),
    path("logout/", views.logout, name="account-logout"),
    path("me/", views.me, name="account-me"),
    path("branding/", views.branding, name="account-branding"),
    path("api-keys/", views.api_keys, name="account-api-keys"),
    path(
        "api-keys/<uuid:key_id>/revoke/",
        views.api_key_revoke,
        name="account-api-key-revoke",
    ),
    path(
        "api-keys/<uuid:key_id>/rotate/",
        views.api_key_rotate,
        name="account-api-key-rotate",
    ),
    path("password-reset/", views.password_reset, name="account-password-reset"),
    path(
        "password-reset/confirm/",
        views.password_reset_confirm,
        name="account-password-reset-confirm",
    ),
]
