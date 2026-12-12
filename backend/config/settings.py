"""Django settings for the SignSeen API (Phase 0 scaffold)."""

import os
import urllib.parse
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent

# Development-only secret values that must never serve production:
# the settings default, the base compose stack value, and the
# placeholder the one-click deploy specs ship for replacement.
_DEV_SECRET_KEYS = {
    "dev-only-insecure-key",
    "dev-only-secret-key-change-me",
    "replace-with-a-generated-secret-before-deploying",
}

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-only-insecure-key")


def _env_int(name: str, default: int) -> int:
    """Integer env var where a BLANK value means 'use the default'.

    Compose passthroughs and copied .env examples routinely set
    variables to empty strings, and os.environ.get's default only
    applies when the variable is absent - int('') crashed settings
    import on staging (#49). A non-blank non-numeric value still
    raises, failing loud on a real misconfiguration.
    """
    raw = os.environ.get(name, "")
    if raw.strip() == "":
        return default
    return int(raw)


DEBUG = os.environ.get("DJANGO_DEBUG", "1") == "1"
ALLOWED_HOSTS = [
    host.strip()
    for host in os.environ.get("DJANGO_ALLOWED_HOSTS", "*").split(",")
    if host.strip()
]

# Fail closed (#313): local development stays zero-config, but a
# deployment that turns DEBUG off must bring a real secret and an
# explicit host list. Starting with the published development
# secret, a placeholder, a short secret, or any-host acceptance is
# a misconfiguration, not a deployment - refuse to start and say
# which value is wrong.
if not DEBUG:
    if (
        not SECRET_KEY.strip()
        or SECRET_KEY in _DEV_SECRET_KEYS
        or len(SECRET_KEY) < 32
    ):
        raise ImproperlyConfigured(
            "DJANGO_SECRET_KEY must be set to a generated secret of "
            "at least 32 characters when DJANGO_DEBUG is off - "
            "generate one with: python3 -c \"import secrets; "
            'print(secrets.token_urlsafe(50))\""'
        )
    if not ALLOWED_HOSTS or "*" in ALLOWED_HOSTS:
        raise ImproperlyConfigured(
            "DJANGO_ALLOWED_HOSTS must list the deployment's "
            "hostnames when DJANGO_DEBUG is off - the wildcard is "
            "a development default. Platform health checks do not "
            "need an entry: /api/health/ answers without host "
            "validation."
        )

INSTALLED_APPS = [
    "corsheaders",
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "rest_framework",
    "rest_framework.authtoken",
    "apps.core",
    "apps.accounts",
    "apps.signing",
    "apps.billing",
    "apps.publicapi",
    "apps.webhooks",
    "apps.mcpserver",
]

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    # Ahead of the host check: platform health checks arrive with
    # an internal IP as Host (see apps.core.middleware).
    "apps.core.middleware.HealthCheckMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

# The app is never meant to be framed by another site.
X_FRAME_OPTIONS = "DENY"

# --- Production hardening (issue #39, #314) ----------------------------------
# Secure defaults when DEBUG is off, each env-overridable so an
# http-only self-host can opt out deliberately; local development
# (DEBUG on) is unaffected. A blank value means unset, like
# _env_int above.


def _env_flag(name: str, default: bool) -> bool:
    raw = os.environ.get(name, "")
    if raw.strip() == "":
        return default
    return raw == "1"


# Behind a TLS-terminating proxy (Caddy, a platform edge), trust its
# forwarded proto so the HTTPS redirect and absolute URLs are
# correct instead of looping. Opt-in on purpose: trusting the
# header from direct clients would let anyone claim https. The
# compose overlays and one-click configs that sit behind such a
# proxy set DJANGO_BEHIND_TLS_PROXY=1.
if _env_flag("DJANGO_BEHIND_TLS_PROXY", False):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
# Client-address resolution for rate limiting (apps.core.client_ip,
# #352): honour CF-Connecting-IP only when the operator states that
# Cloudflare is in front of the deployment and overwrites the
# header. Default off: without Cloudflare any client can forge the
# header and choose its own rate-limit bucket. A deployment behind
# Cloudflare must set TRUST_CF_CONNECTING_IP=1, or its rate limits
# key on the proxy peer address and all clients share one bucket.
# Blank means off, like _env_flag above.
TRUST_CF_CONNECTING_IP = _env_flag("TRUST_CF_CONNECTING_IP", False)
# Honour a single-value X-Forwarded-For only when the operator states
# that the proxy in front of the API overwrites the header instead of
# appending to a client-supplied chain (#360). The bundled Caddyfile
# overwrites it, so the bundled compose overlays set
# TRUST_PROXY_FORWARDED_FOR=1; without it, a deployment without
# Cloudflare keys its rate limits on the Caddy container address and
# all clients share one bucket. Code default off: an API reachable
# directly, or behind an appending proxy, must never trust the
# header. CF-Connecting-IP takes precedence when both flags are on
# (see apps.core.client_ip). Blank means off, like _env_flag above.
TRUST_PROXY_FORWARDED_FOR = _env_flag("TRUST_PROXY_FORWARDED_FOR", False)
# Secure cookies default ON when DEBUG is off; override explicitly
# for an http-only deployment.
SESSION_COOKIE_SECURE = _env_flag("DJANGO_SECURE_COOKIES", not DEBUG)
CSRF_COOKIE_SECURE = SESSION_COOKIE_SECURE
# Redirect plain HTTP to HTTPS by default in production. Behind a
# TLS proxy this needs DJANGO_BEHIND_TLS_PROXY=1 (above) or every
# request looks like http and the redirect loops; the health probe
# answers ahead of the redirect, so platform checks over http
# still pass. Http-only self-hosts set DJANGO_SECURE_SSL_REDIRECT=0.
SECURE_SSL_REDIRECT = _env_flag("DJANGO_SECURE_SSL_REDIRECT", not DEBUG)
# HSTS for a year by default in production, subdomains included.
# Preload stays off unless explicitly enabled: it is hard to undo
# and needs a separate submission. Http-only self-hosts set
# DJANGO_HSTS_SECONDS=0.
SECURE_HSTS_SECONDS = _env_int(
    "DJANGO_HSTS_SECONDS", 0 if DEBUG else 31536000
)
SECURE_HSTS_INCLUDE_SUBDOMAINS = SECURE_HSTS_SECONDS > 0
SECURE_HSTS_PRELOAD = _env_flag("DJANGO_HSTS_PRELOAD", False)
# Login brute-force guard (apps.accounts): failed attempts allowed per
# email+IP inside the window before the login endpoint answers 429.
LOGIN_MAX_FAILED_ATTEMPTS = _env_int("LOGIN_MAX_FAILED_ATTEMPTS", 10)
LOGIN_FAILURE_WINDOW_SECONDS = _env_int("LOGIN_FAILURE_WINDOW_SECONDS", 900)
# Email verification (#309): the signed verification link lives this
# long, and a signed-in unverified account may request this many
# resends inside the window before the resend endpoint answers 429.
EMAIL_VERIFICATION_TIMEOUT_SECONDS = _env_int(
    "EMAIL_VERIFICATION_TIMEOUT_SECONDS", 86400
)
EMAIL_VERIFICATION_RESEND_MAX = _env_int("EMAIL_VERIFICATION_RESEND_MAX", 5)
EMAIL_VERIFICATION_RESEND_WINDOW_SECONDS = _env_int(
    "EMAIL_VERIFICATION_RESEND_WINDOW_SECONDS", 3600
)
# Anonymous sender verification (#370): a sender without a verified
# account matching sender_email confirms control of the address with
# a code emailed to it before signing links are sent. The code lives
# this long, allows this many wrong guesses, and code requests are
# capped per document and per sender address inside the window.
SENDER_VERIFICATION_CODE_TTL_SECONDS = _env_int(
    "SENDER_VERIFICATION_CODE_TTL_SECONDS", 900
)
SENDER_VERIFICATION_MAX_ATTEMPTS = _env_int(
    "SENDER_VERIFICATION_MAX_ATTEMPTS", 5
)
SENDER_VERIFICATION_REQUEST_MAX = _env_int(
    "SENDER_VERIFICATION_REQUEST_MAX", 5
)
SENDER_VERIFICATION_REQUEST_WINDOW_SECONDS = _env_int(
    "SENDER_VERIFICATION_REQUEST_WINDOW_SECONDS", 3600
)
# Auth rate limits (#331): a higher per-email login failure cap
# across addresses (the per email-plus-address cap above still
# applies first), password-reset request caps per address-plus-email
# and per email, and a signup attempt cap per address-plus-email.
LOGIN_MAX_FAILED_ATTEMPTS_PER_EMAIL = _env_int(
    "LOGIN_MAX_FAILED_ATTEMPTS_PER_EMAIL", 50
)
PASSWORD_RESET_MAX_PER_IP_EMAIL = _env_int(
    "PASSWORD_RESET_MAX_PER_IP_EMAIL", 5
)
PASSWORD_RESET_MAX_PER_EMAIL = _env_int("PASSWORD_RESET_MAX_PER_EMAIL", 10)
PASSWORD_RESET_RATE_WINDOW_SECONDS = _env_int(
    "PASSWORD_RESET_RATE_WINDOW_SECONDS", 3600
)
SIGNUP_MAX_PER_IP_EMAIL = _env_int("SIGNUP_MAX_PER_IP_EMAIL", 10)
SIGNUP_RATE_WINDOW_SECONDS = _env_int("SIGNUP_RATE_WINDOW_SECONDS", 3600)
# Session token maximum age (#337): absolute from creation, 30 days
# by default. An expired token answers 401 and is deleted; signing
# in again mints a fresh one.
AUTH_TOKEN_MAX_AGE_SECONDS = _env_int(
    "AUTH_TOKEN_MAX_AGE_SECONDS", 30 * 24 * 3600
)
# Password reset link lifetime (#343): 24 hours, matching the reset
# email text. Pinned here so a framework default change cannot
# silently move the real lifetime away from the stated one.
PASSWORD_RESET_TIMEOUT = 86400
# Two-step authentication (apps.accounts.two_step, #264): a sign-in
# challenge token (issued after the first factor checks out) lives
# this long, and allows this many second-factor attempts before it
# is invalidated and the sign-in must start over. The per-challenge
# limit is not the guessing bound (#365): a correct first factor
# mints a fresh challenge, so a per-account counter locks the second
# factor after this many failed attempts (across every challenge
# and first-factor path) for this many seconds. The defaults mirror
# the login brute-force guard above (10 failures, 15 minutes).
# TWO_STEP_ENCRYPTION_KEY, when set, is the Fernet key that encrypts
# stored TOTP secrets; otherwise the key is derived from SECRET_KEY.
TWO_STEP_CHALLENGE_TTL_SECONDS = _env_int("TWO_STEP_CHALLENGE_TTL_SECONDS", 600)
TWO_STEP_MAX_CHALLENGE_ATTEMPTS = _env_int("TWO_STEP_MAX_CHALLENGE_ATTEMPTS", 5)
TWO_STEP_MAX_FAILED_ATTEMPTS = _env_int("TWO_STEP_MAX_FAILED_ATTEMPTS", 10)
TWO_STEP_LOCKOUT_SECONDS = _env_int("TWO_STEP_LOCKOUT_SECONDS", 900)
TWO_STEP_ENCRYPTION_KEY = os.environ.get("TWO_STEP_ENCRYPTION_KEY", "")
# SSRF guard escape hatch for local development only (issue #39).
URL_FETCH_ALLOW_PRIVATE = os.environ.get("URL_FETCH_ALLOW_PRIVATE", "0") == "1"
# Public verification rate limiting (#74): 1/min, 20/hour per IP.
# The Playwright suite disables it so one spec can check both a valid
# and an invalid document without waiting out the minute window; the
# limiter itself is covered by backend tests with the default on.
VERIFY_RATE_LIMIT_ENABLED = (
    os.environ.get("VERIFY_RATE_LIMIT_ENABLED", "1") == "1"
)
# Public API rate limits (#260): per API key, fixed windows in the
# cache (same pattern as the verify limiter). Env-overridable so a
# deployment can raise them without a code change.
API_KEY_RATE_LIMIT_MINUTE = _env_int("API_KEY_RATE_LIMIT_MINUTE", 100)
API_KEY_RATE_LIMIT_HOUR = _env_int("API_KEY_RATE_LIMIT_HOUR", 5000)
# Webhook deliveries (#261): seconds a receiver has to answer the
# first attempt, failed attempts in a row before an endpoint is
# auto-disabled, and total attempts per delivery (1 initial + 5
# retries with backoff). WEBHOOK_ENCRYPTION_KEY, when set, is the
# Fernet key that encrypts stored signing secrets; otherwise the
# key is derived from SECRET_KEY (see apps.webhooks.crypto).
WEBHOOK_DELIVERY_TIMEOUT = _env_int("WEBHOOK_DELIVERY_TIMEOUT", 5)
WEBHOOK_MAX_CONSECUTIVE_FAILURES = _env_int(
    "WEBHOOK_MAX_CONSECUTIVE_FAILURES", 5
)
WEBHOOK_MAX_ATTEMPTS = _env_int("WEBHOOK_MAX_ATTEMPTS", 6)
WEBHOOK_ENCRYPTION_KEY = os.environ.get("WEBHOOK_ENCRYPTION_KEY", "")
# First delivery attempts run off-request in a daemon thread so a
# slow receiver cannot stall the ceremony that emitted the event;
# the retry command is the durability backstop (docs/webhooks.md).
# Set WEBHOOK_DELIVERY_ASYNC=0 for synchronous first attempts.
WEBHOOK_DELIVERY_ASYNC = (
    os.environ.get("WEBHOOK_DELIVERY_ASYNC", "1") == "1"
)
# Overall bound on a web-page render (issue #64): a slow page must fail
# with a clean error well before the front proxy gives up (~100s).
URL_RENDER_TIMEOUT_SECONDS = _env_int("URL_RENDER_TIMEOUT_SECONDS", 60)

# The web app is served from a different origin than this API in the
# compose dev stack (localhost:3000 -> localhost:8000), and browsers
# refuse those calls without CORS permission. Same-origin deployments
# (one proxy in front of both) don't need it and are unaffected.
# Comma-separated env override, e.g. for a split-origin deployment.
CORS_ALLOWED_ORIGINS = [
    origin.strip()
    for origin in os.environ.get(
        "CORS_ALLOWED_ORIGINS",
        "http://localhost:3000,http://127.0.0.1:3000",
    ).split(",")
    if origin.strip()
]
# The draft token (#89) travels as an X-Draft-Token header. A browser
# only sends it after a preflight that lists it, and the default
# allowed-headers set does not include it - without this, every
# draft-token call (field placement, send) fails the preflight and
# the browser blocks the request outright.
from corsheaders.defaults import default_headers

CORS_ALLOW_HEADERS = list(default_headers) + ["x-draft-token"]

ROOT_URLCONF = "config.urls"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }
}

# Use Postgres when DATABASE_URL is set (docker-compose, staging, prod).
_db_url = os.environ.get("DATABASE_URL")
if _db_url:
    _u = urllib.parse.urlparse(_db_url)
    DATABASES["default"] = {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": _u.path.lstrip("/"),
        "USER": _u.username,
        "PASSWORD": _u.password,
        "HOST": _u.hostname,
        "PORT": _u.port or 5432,
    }

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Cache (issue #223): the verify rate limiter and the login-failure
# counter both use Django's cache, and production runs 2 gunicorn
# workers - with the default per-process local-memory cache each worker
# counted on its own, so the effective limits were doubled and split
# arbitrarily. When REDIS_URL is set (all docker-compose stacks set it
# to the redis service below), both workers share one cache. Without it
# - local runs, tests, CI - the default local-memory cache applies.
_REDIS_URL = os.environ.get("REDIS_URL", "").strip()
if _REDIS_URL:
    CACHES = {
        "default": {
            "BACKEND": "django_redis.cache.RedisCache",
            "LOCATION": _REDIS_URL,
            "OPTIONS": {"CLIENT_CLASS": "django_redis.client.DefaultClient"},
        }
    }
else:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        }
    }

# Sender accounts (apps.accounts): email is the login.
AUTH_USER_MODEL = "accounts.Account"

REST_FRAMEWORK = {
    # JSON only: this is a JSON API, and the default browsable-API
    # renderer needs template configuration this project does not
    # carry - a browser navigating straight to an API URL (Accept:
    # text/html) otherwise 500s instead of returning the JSON error.
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
    ],
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "apps.core.authentication.ExpiringTokenAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ],
}

# --- Freemium limits (scope §3.6) -------------------------------------------
FREE_PENDING_DOC_LIMIT = 1
# Draft caps (#89): drafts never count toward the pending limit.
FREE_DRAFT_LIMIT = 3
PREMIUM_DRAFT_LIMIT = 10
FREE_STORAGE_BYTES = 100 * 1024 * 1024  # 100 MB total
# Premium storage cap: 5 GB default, sized for the $5/mo price
# (documents are PDFs; 5 GB is thousands of typical documents).
PREMIUM_STORAGE_BYTES = _env_int(
    "PREMIUM_STORAGE_BYTES", 5 * 1024 * 1024 * 1024
)

# --- Email (transactional: signed copies, password resets) ------------------
# Default backend prints to the server log; set EMAIL_HOST for real SMTP.
EMAIL_BACKEND = os.environ.get(
    "EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend"
)
EMAIL_HOST = os.environ.get("EMAIL_HOST", "")
EMAIL_PORT = _env_int("EMAIL_PORT", 587)
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = os.environ.get("EMAIL_USE_TLS", "1") == "1"
# A blank value must not wipe the default: the compose files pass this
# variable through with an empty default, and os.environ.get only falls
# back when the variable is absent - the same empty-string trap as
# _env_int above. Without the fallback every invite is rejected with
# an invalid from-address (#98).
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL") or (
    "SignSeen <hello@getsignseen.com>"
)

# --- E2E fixtures -----------------------------------------------------------
# Set only by docker-compose.test.yml. Gates the seed_e2e management
# command, which creates known-password test accounts.
ENABLE_E2E_FIXTURES = os.environ.get("ENABLE_E2E_FIXTURES", "0") == "1"

# --- Stripe billing (premium tier) ------------------------------------------
# All optional: with no keys set, billing endpoints answer 503 and the app
# runs free-tier only. STRIPE_PRICE_ID is the Price created in the Stripe
# dashboard; no amount is hardcoded here. Premium is sold monthly and
# annually - one Stripe Price per plan;
# STRIPE_PRICE_ID remains as the legacy monthly fallback.
STRIPE_SECRET_KEY = os.environ.get("STRIPE_SECRET_KEY", "")
STRIPE_PUBLISHABLE_KEY = os.environ.get("STRIPE_PUBLISHABLE_KEY", "")
STRIPE_PRICE_ID = os.environ.get("STRIPE_PRICE_ID", "")
STRIPE_PRICE_ID_MONTHLY = (
    os.environ.get("STRIPE_PRICE_ID_MONTHLY", "") or STRIPE_PRICE_ID
)
STRIPE_PRICE_ID_ANNUAL = os.environ.get("STRIPE_PRICE_ID_ANNUAL", "")
STRIPE_WEBHOOK_SECRET = os.environ.get("STRIPE_WEBHOOK_SECRET", "")
# Billing lifecycle (issue #36): days a payment-failed premium account
# stays suspended before it expires, and days an expired account's
# stored documents are kept before they are purged.
BILLING_SUSPENSION_DAYS = _env_int("BILLING_SUSPENSION_DAYS", 180)
BILLING_PURGE_DAYS = _env_int("BILLING_PURGE_DAYS", 180)

# --- Google sign-in (OAuth for sender accounts, scope §3.10) ----------------
# All optional: with no client ID set, /api/auth/google/ answers 503 and
# password accounts are the only login. The web app uses the same client
# ID as NEXT_PUBLIC_GOOGLE_CLIENT_ID.
GOOGLE_OAUTH_CLIENT_ID = os.environ.get("GOOGLE_OAUTH_CLIENT_ID", "")

# --- Single sign-on via OpenID Connect (#263) ------------------------------
# Providers are configured in the database (see the
# configure_sso_provider management command and
# docs/single-sign-on.md), not here. SSO_ENCRYPTION_KEY, when set,
# is the Fernet key that encrypts stored OIDC client secrets;
# otherwise the key is derived from SECRET_KEY (same pattern as
# two-step and webhook secrets). SSO_STATE_TTL_SECONDS is how long
# a sign-in attempt may take between the authorization redirect and
# the callback; SSO_HTTP_TIMEOUT_SECONDS bounds each request to the
# provider (discovery, JWKS, code exchange).
SSO_ENCRYPTION_KEY = os.environ.get("SSO_ENCRYPTION_KEY", "")
SSO_STATE_TTL_SECONDS = _env_int("SSO_STATE_TTL_SECONDS", 600)
SSO_HTTP_TIMEOUT_SECONDS = _env_int("SSO_HTTP_TIMEOUT_SECONDS", 10)

# File storage for uploads, evidence images, and sealed PDFs.
# (Object storage like GCS comes with the hosted deployment; local disk is
# the self-host default.)
MEDIA_ROOT = BASE_DIR / "media"
# Storage-internal only (#308): files under MEDIA_ROOT are served
# by authorized API endpoints, never at MEDIA_URL.
MEDIA_URL = "/media/"

# Public base URL of the Next.js web app, used to build signing links.
FRONTEND_URL = os.environ.get("FRONTEND_URL", "http://localhost:3000")
