from django.urls import path

from . import sso_views, views

urlpatterns = [
    path("signup/", views.signup, name="account-signup"),
    path("verify-email/", views.verify_email, name="account-verify-email"),
    path(
        "verify-email/resend/",
        views.resend_verification_email,
        name="account-verify-email-resend",
    ),
    path("login/", views.login, name="account-login"),
    path("login/two-step/", views.login_two_step, name="account-login-two-step"),
    path("google/", views.google_login, name="account-google-login"),
    path("sso/providers/", sso_views.sso_providers, name="account-sso-providers"),
    path("sso/login/", sso_views.sso_login, name="account-sso-login"),
    path("sso/callback/", sso_views.sso_callback, name="account-sso-callback"),
    path("two-step/setup/", views.two_step_setup, name="account-two-step-setup"),
    path(
        "two-step/confirm/",
        views.two_step_confirm,
        name="account-two-step-confirm",
    ),
    path(
        "two-step/disable/",
        views.two_step_disable,
        name="account-two-step-disable",
    ),
    path(
        "two-step/recovery-codes/",
        views.two_step_recovery_codes,
        name="account-two-step-recovery-codes",
    ),
    path("logout/", views.logout, name="account-logout"),
    path("me/", views.me, name="account-me"),
    path("branding/", views.branding, name="account-branding"),
    path(
        "branding/<uuid:account_id>/logo/",
        views.brand_logo,
        name="account-brand-logo",
    ),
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
