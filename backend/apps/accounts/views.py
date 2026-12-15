"""Account API: signup, login, logout, me, password reset.

Tokens are DRF authtokens (``Authorization: Token <key>``), which work
cross-origin for the Next.js app without cookie/CORS plumbing.
"""

import logging
import re

import stripe
from django.contrib.auth import authenticate
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.core import signing
from django.core.mail import send_mail
from django.core.cache import cache
from django.conf import settings
from django.db import transaction
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from django.db.models import Q
from django.utils import timezone
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from rest_framework import status
from rest_framework.authtoken.models import Token
from rest_framework.decorators import api_view, authentication_classes, parser_classes, permission_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from apps.core.authentication import issue_token
from apps.core.client_ip import client_ip
from apps.core.security_log import log_security_event
from apps.signing.file_access import brand_logo_url as _brand_logo_url
from apps.signing.file_access import (
    delete_session_evidence_files as _delete_session_evidence_files,
)

from .google_auth import verify_google_id_token
from .legal_versions import PRIVACY_VERSION, TERMS_VERSION
from .models import Account, ApiKey, RecoveryCode
from .sso import enforcing_provider_for_email
from .two_step import (
    SecondFactorResult,
    consume_challenge,
    decrypt_totp_secret,
    encrypt_totp_secret,
    hash_recovery_code,
    invalidate_challenge,
    issue_challenge,
    matched_totp_timestep,
    new_recovery_codes,
    new_totp_secret,
    provisioning_uri,
    second_factor_locked,
    verify_second_factor,
)

log = logging.getLogger(__name__)
stripe.api_key = settings.STRIPE_SECRET_KEY


def _claim_documents(account: Account) -> None:
    """Attach this email's unattached documents to the account.

    Free one-off sends are keyed by sender email with no owner (scope
    §3.10). When that sender signs up or logs in, those documents become
    theirs - otherwise they'd block sends (the pending limit is keyed on
    email) while never appearing in their dashboard.
    """
    from apps.signing.models import Document

    # Claiming is keyed by email address alone, so it requires proof
    # of control of that address (#309). An unverified account -
    # registered with an address the registrant may not control -
    # claims nothing; the documents stay owner-less until the
    # address is verified.
    if not account.email_verified:
        return
    Document.objects.filter(
        owner__isnull=True, sender_email__iexact=account.email
    ).update(owner=account)


_VERIFICATION_SALT = "signseen-email-verification"


def _verification_token(account: Account) -> str:
    """A signed, timestamped verification token for this account.
    The email address rides inside the signature, so a token minted
    for one address never verifies another."""
    return signing.dumps(
        {"uid": str(account.pk), "email": account.email},
        salt=_VERIFICATION_SALT,
    )


def _send_verification_email(account: Account) -> None:
    uid = urlsafe_base64_encode(force_bytes(str(account.pk)))
    token = _verification_token(account)
    verify_url = (
        f"{settings.FRONTEND_URL}/verify-email?uid={uid}&token={token}"
    )
    send_mail(
        "Verify your SignSeen email address",
        "Verify your email address here:\n\n"
        f"{verify_url}\n\n"
        "If you did not create this account, ignore this email.",
        settings.DEFAULT_FROM_EMAIL,
        [account.email],
        fail_silently=True,
    )


def _adopt_verified_identity(account: Account) -> None:
    """A Google / SSO identity has proven control of the account's
    email address (#309).

    For an already verified account nothing changes - a password the
    verified owner set stays valid. For an unverified account the
    existing password was set without proof of inbox control, so it
    is invalidated, existing session tokens are deleted, and the
    address is marked verified. The caller mints a fresh token for
    the identity sign-in afterwards.
    """
    if account.email_verified:
        return
    account.set_unusable_password()
    account.email_verified = True
    account.save(update_fields=["password", "email_verified"])
    Token.objects.filter(user=account).delete()

_token_generator = PasswordResetTokenGenerator()


def _error(message, code=status.HTTP_400_BAD_REQUEST):
    return Response({"error": message}, status=code)


def _rate_limit_hit(key: str, maximum: int, window: int) -> bool:
    """Count one attempt against a fixed-window cap (#331). True
    when the cap is already used up (the attempt is refused and
    counts nothing further); otherwise the attempt is counted and
    False is returned."""
    count = cache.get(key, 0)
    if count >= maximum:
        return True
    cache.set(key, count + 1, timeout=window)
    return False


def _has_control_chars(value: str) -> bool:
    """Newlines and other control characters, which must never reach
    a stored brand name (they can inject extra lines into the
    certificate header)."""
    return any(ord(ch) < 32 or ord(ch) == 127 for ch in value)


def _account_payload(account: Account) -> dict:
    return {
        "id": str(account.id),
        "email": account.email,
        "name": account.name,
        "tier": account.tier,
        "is_premium": account.is_premium,
        "alerts_enabled": account.alerts_enabled,
        "billing_status": account.billing_status,
        "two_step_enabled": account.two_step_enabled,
        "email_verified": account.email_verified,
        "terms_accepted_version": account.terms_accepted_version,
        "privacy_accepted_version": account.privacy_accepted_version,
        "terms_privacy_accepted_at": (
            account.terms_privacy_accepted_at.isoformat()
            if account.terms_privacy_accepted_at
            else None
        ),
    }


def _clean_name(value) -> str | None:
    """A submitted account name, stripped, or None when it is not a
    usable string. Rejects overlong values rather than truncating."""
    if not isinstance(value, str):
        return None
    name = value.strip()
    if len(name) > 120:
        return None
    return name


def _terms_privacy_acknowledged(request) -> bool:
    """The signup acknowledgment (#439) is an explicit true - a
    missing field, a false, or a truthy string all refuse, so no
    account is created without the unchecked box being checked."""
    return request.data.get("terms_privacy_acknowledged") is True


def _acknowledgment_fields() -> dict:
    """The accepted-version record stamped on a new account."""
    return {
        "terms_accepted_version": TERMS_VERSION,
        "privacy_accepted_version": PRIVACY_VERSION,
        "terms_privacy_accepted_at": timezone.now(),
    }


@api_view(["POST"])
@permission_classes([AllowAny])
@authentication_classes([])
def signup(request):
    email = (request.data.get("email") or "").strip().lower()
    password = request.data.get("password") or ""
    if "@" not in email:
        return _error("a valid email is required")
    if len(password) < 10:
        return _error("password must be at least 10 characters")
    name = ""
    if "name" in request.data:
        cleaned = _clean_name(request.data.get("name"))
        if cleaned is None:
            return _error("name must be at most 120 characters")
        name = cleaned
    # Terms and Privacy acknowledgment (#439): no account without
    # it. Checked before the flooding guard so a refused attempt
    # does not spend rate-limit budget.
    if not _terms_privacy_acknowledged(request):
        return _error(
            "acknowledge the Terms of Service and Privacy Policy "
            "to create an account"
        )
    # Signup flooding guard (#331): attempts per client address
    # plus email. The duplicate-account 409 below is unchanged for
    # attempts inside the cap.
    if _rate_limit_hit(
        f"signup:{client_ip(request)}:{email}",
        settings.SIGNUP_MAX_PER_IP_EMAIL,
        settings.SIGNUP_RATE_WINDOW_SECONDS,
    ):
        return _error("too many signup attempts - try again later", 429)
    # SSO enforcement (#309): a domain whose organisation requires
    # SSO sign-in gets no password account at all - creating one
    # would leave a password credential the enforcement is meant to
    # rule out, and would pre-register the address ahead of its
    # owner.
    enforcing = enforcing_provider_for_email(email)
    if enforcing is not None:
        return _error(
            f"sign in with {enforcing.name} instead - password "
            "accounts are disabled for this organisation",
            403,
        )
    if Account.objects.filter(email=email).exists():
        return _error("an account with this email already exists", 409)
    account = Account.objects.create_user(
        email=email, password=password, name=name, **_acknowledgment_fields()
    )
    # Unverified until the verification link is used (#309): no
    # document claiming happens at signup.
    _send_verification_email(account)
    log_security_event("account.signup", account.id, request)
    token = issue_token(account)
    return Response(
        {"token": token.key, "account": _account_payload(account)},
        status=status.HTTP_201_CREATED,
    )


def _second_factor_error(account, result, request):
    """The error response for a failed second-factor verification,
    or None when it succeeded. LOCKED answers 429 (the code was not
    checked and nothing was spent); a wrong or replayed code
    answers 401, including the failure that engages the lockout.
    Shared by sign-in redemption and the management endpoints below
    so every second-factor check answers the same way (#365)."""
    if result is SecondFactorResult.OK:
        return None
    if result is SecondFactorResult.LOCKED or second_factor_locked(account):
        log_security_event("auth.two_step_lockout", account.id, request)
    if result is SecondFactorResult.LOCKED:
        return _error(
            "too many failed verification attempts - try again later", 429
        )
    return _error("invalid verification code", 401)


def _login_response(account: Account, request=None):
    """The sign-in answer for an account whose first factor just
    checked out (password, or Google). Two-step accounts get a
    challenge token instead of a session token - the session token
    only follows the second factor (see login_two_step). Accounts
    without two-step get the session token straight away, so their
    sign-in is unchanged.

    A second-factor lockout (#365) refuses here, before a challenge
    is minted: the first factor has already checked out, so the
    refusal leaks nothing, and no fresh challenge can be looped for
    more guesses until the window lapses. The SSO callback applies
    the same check before issuing its challenge."""
    if account.two_step_enabled:
        if second_factor_locked(account):
            log_security_event("auth.two_step_lockout", account.id, request)
            return _error(
                "too many failed verification attempts - try again later",
                429,
            )
        return Response(
            {
                "two_step_required": True,
                "challenge_token": issue_challenge(account.id),
            }
        )
    token = issue_token(account)
    return Response({"token": token.key, "account": _account_payload(account)})


def _login_failure_key(request, email: str) -> str:
    return f"login-fail:{email}:{client_ip(request)}"


def _login_failure_email_key(email: str) -> str:
    return f"login-fail-email:{email}"


@api_view(["POST"])
@permission_classes([AllowAny])
@authentication_classes([])
def login(request):
    email = (request.data.get("email") or "").strip().lower()
    # Brute-force guard (issue #39): after LOGIN_MAX_FAILED_ATTEMPTS
    # failures for this email+IP inside the window, refuse attempts
    # (even with the right password) until the window lapses. A
    # successful login clears the counter.
    fail_key = _login_failure_key(request, email)
    email_fail_key = _login_failure_email_key(email)
    failures = cache.get(fail_key, 0)
    email_failures = cache.get(email_fail_key, 0)
    # Per email-plus-address cap, plus a higher per-email cap across
    # addresses so distributed guessing against one account is
    # bounded too (#331).
    if (
        failures >= settings.LOGIN_MAX_FAILED_ATTEMPTS
        or email_failures >= settings.LOGIN_MAX_FAILED_ATTEMPTS_PER_EMAIL
    ):
        log_security_event("auth.login_lockout", request=request)
        return _error("too many failed login attempts - try again later", 429)
    password = request.data.get("password") or ""
    account = authenticate(request, username=email, password=password)
    if account is None:
        cache.set(
            fail_key, failures + 1,
            timeout=settings.LOGIN_FAILURE_WINDOW_SECONDS,
        )
        cache.set(
            email_fail_key, email_failures + 1,
            timeout=settings.LOGIN_FAILURE_WINDOW_SECONDS,
        )
        known = (
            Account.objects.filter(email=email)
            .values_list("id", flat=True)
            .first()
        )
        log_security_event("auth.login_failed", known, request)
        # Same message for unknown email vs wrong password (no enumeration).
        return _error("invalid email or password", 401)
    # A correct password clears the login failure counters only.
    # The per-account second-factor counter (#365) is separate
    # state and is not cleared by first-factor success - clearing
    # it here is what would let second-factor guesses loop across
    # fresh challenges.
    cache.delete(fail_key)
    cache.delete(email_fail_key)
    # SSO enforcement (#263): this domain's organisation requires
    # sign-in through its identity provider - a correct password
    # still does not sign in. The check runs after authentication
    # succeeds, so an unknown email still answers the generic
    # invalid-credentials message above.
    enforcing = enforcing_provider_for_email(email)
    if enforcing is not None:
        return _error(
            f"sign in with {enforcing.name} instead - password "
            "sign-in is disabled for this organisation",
            403,
        )
    _claim_documents(account)
    return _login_response(account, request)


@api_view(["POST"])
@permission_classes([AllowAny])
@authentication_classes([])
def login_two_step(request):
    """Second step of sign-in for two-step accounts (#264).

    The challenge token came from login/, google/, or the SSO
    callback after the first factor checked out - every path
    redeems here, so the per-account failure counter and lockout
    (#365) gate all of them. Present a TOTP code from the
    authenticator app, or a recovery code (single-use: a matching
    code is spent here). Too many failed attempts invalidate the
    challenge, so the sign-in must start over from the first factor;
    failed attempts also count against the account across
    challenges, and once that cap is reached the second factor is
    locked for the lockout window - attempts during the lockout
    answer 429 and spend nothing. A wrong or replayed code, an
    expired challenge, and an unknown token all answer the same 401.
    """
    code = request.data.get("code") or ""
    recovery_code = request.data.get("recovery_code") or ""
    if not code and not recovery_code:
        return _error("a verification code or recovery code is required")
    account_id = consume_challenge(request.data.get("challenge_token") or "")
    if account_id is None:
        return _error(
            "invalid or expired sign-in challenge - sign in again", 401
        )
    try:
        account = Account.objects.get(pk=account_id, is_active=True)
    except (Account.DoesNotExist, ValueError):
        invalidate_challenge(request.data.get("challenge_token") or "")
        return _error(
            "invalid or expired sign-in challenge - sign in again", 401
        )
    if not account.two_step_enabled:
        invalidate_challenge(request.data.get("challenge_token") or "")
        return _error("two-step authentication is not enabled", 409)
    result = verify_second_factor(
        account, code=code, recovery_code=recovery_code
    )
    if result is SecondFactorResult.LOCKED:
        invalidate_challenge(request.data.get("challenge_token") or "")
    error = _second_factor_error(account, result, request)
    if error is not None:
        return error
    invalidate_challenge(request.data.get("challenge_token") or "")
    _claim_documents(account)
    token = issue_token(account)
    return Response({"token": token.key, "account": _account_payload(account)})


BRAND_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def _branding_payload(account: Account) -> dict:
    return {
        "brand_name": account.brand_name,
        "brand_color": account.brand_color,
        "brand_logo": _brand_logo_url(account),
    }


@api_view(["GET"])
@permission_classes([AllowAny])
@authentication_classes([])
def brand_logo(request, account_id):
    """The account's brand logo, public by design (#308): signers
    see it in the ceremony without an account. Only the logo file
    is served - no other stored file has a public route."""
    account = get_object_or_404(Account, pk=account_id)
    if not account.brand_logo:
        return Response({"detail": "no brand logo"}, status=404)
    try:
        handle = account.brand_logo.open("rb")
    except (FileNotFoundError, OSError):
        return Response({"detail": "no brand logo"}, status=404)
    content_type = "image/png"
    name = account.brand_logo.name.lower()
    if name.endswith((".jpg", ".jpeg")):
        content_type = "image/jpeg"
    elif name.endswith(".gif"):
        content_type = "image/gif"
    elif name.endswith(".webp"):
        content_type = "image/webp"
    elif name.endswith(".svg"):
        content_type = "image/svg+xml"
    response = FileResponse(handle, content_type=content_type)
    # An uploaded SVG must never script in this origin when opened
    # directly; as an <img> source it renders the same either way.
    response["Content-Security-Policy"] = "sandbox"
    response["X-Content-Type-Options"] = "nosniff"
    return response


@api_view(["GET", "PATCH"])
@permission_classes([IsAuthenticated])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def branding(request):
    """Custom branding (premium; scope §3.6).

    GET returns the account's current branding for any signed-in
    account. PATCH is premium-only and accepts multipart (with a logo
    file) or JSON: brand_name, brand_color (#RRGGBB), brand_logo.
    Only the fields present in the request are changed; an empty
    name/color clears that field back to the SignSeen default.
    """
    account = request.user
    if request.method == "GET":
        return Response(_branding_payload(account))

    if not account.is_premium:
        return _error("custom branding is a premium feature", 403)

    update_fields = []
    if "brand_name" in request.data:
        name = (request.data.get("brand_name") or "").strip()
        if _has_control_chars(name):
            return _error(
                "brand_name must not contain newlines or control characters"
            )
        account.brand_name = name
        update_fields.append("brand_name")
    if "brand_color" in request.data:
        color = (request.data.get("brand_color") or "").strip()
        if color and not BRAND_COLOR_RE.match(color):
            return _error("brand_color must be a hex color like #2563eb")
        account.brand_color = color
        update_fields.append("brand_color")
    logo = request.FILES.get("brand_logo") or request.data.get("brand_logo")
    if logo is not None and hasattr(logo, "read"):
        account.brand_logo = logo
        update_fields.append("brand_logo")
    if update_fields:
        account.save(update_fields=update_fields)
    return Response(_branding_payload(account))


@api_view(["POST"])
@permission_classes([AllowAny])
@authentication_classes([])
def google_login(request):
    """Sign up / log in with Google (scope §3.10).

    The Google ID token is verified server-side; the account is keyed
    by its verified email, so a Google sign-in for an existing password
    account links to that account (same id, tier, and library) instead
    of creating a duplicate. Linking to an unverified account
    invalidates its pre-registered password (#309). New accounts get
    an unusable password - they can set one later via password reset.
    """
    if not settings.GOOGLE_OAUTH_CLIENT_ID:
        return _error("google sign-in is not configured on this server", 503)
    try:
        identity = verify_google_id_token(request.data.get("id_token") or "")
    except ValueError:
        return _error("invalid google credential", 401)
    # SSO enforcement (#263): this domain's organisation requires
    # sign-in through its identity provider, not Google.
    enforcing = enforcing_provider_for_email(identity["email"])
    if enforcing is not None:
        return _error(
            f"sign in with {enforcing.name} instead - Google sign-in "
            "is disabled for this organisation",
            403,
        )
    account = Account.objects.filter(email=identity["email"]).first()
    if account is None and not _terms_privacy_acknowledged(request):
        # A Google sign-in that would create the account needs the
        # same acknowledgment as password signup (#439). An existing
        # account signs in without it - acknowledgment gates
        # creation, not sign-in. The login page sends no
        # acknowledgment, so a first Google sign-in there is
        # directed to the signup page, where the box lives.
        return _error(
            "acknowledge the Terms of Service and Privacy Policy "
            "to create an account - use the signup page and check "
            "the acknowledgment box, then continue with Google"
        )
    if account is None:
        # A verified Google name seeds the account; an overlong one is
        # dropped rather than stored truncated. The Google identity
        # proves control of the address, so the account starts
        # verified (#309).
        google_name = _clean_name(identity.get("name"))
        account = Account.objects.create_user(
            email=identity["email"],
            name=google_name or "",
            email_verified=True,
            **_acknowledgment_fields(),
        )
    else:
        _adopt_verified_identity(account)
    _claim_documents(account)
    return _login_response(account, request)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def logout(request):
    Token.objects.filter(user=request.user).delete()
    return Response({"status": "logged out"})


def _cancel_stripe_subscription(account: Account) -> str | None:
    """Cancel the Stripe subscription, if one is recorded.

    Returns an error string when the cancel fails, else None. A
    subscription Stripe no longer knows (already cancelled, or an id
    left over from an expired account) is not an error - there is
    nothing left to stop. Billing is only attempted when Stripe is
    configured on this server; self-hosted instances without billing
    skip it entirely.
    """
    if not account.stripe_subscription_id:
        return None
    if not settings.STRIPE_SECRET_KEY:
        return None
    try:
        stripe.Subscription.delete(account.stripe_subscription_id)
    except stripe.InvalidRequestError:
        log.info("stripe subscription already gone for account %s", account.id)
    except stripe.StripeError as exc:
        log.exception("stripe subscription cancel failed")
        return str(exc)
    return None


def _delete_owned_documents(account: Account) -> None:
    """Delete the account's stored documents and their files.

    Documents owned by the account, plus owner-less documents sent
    from the account's email (the same rule _claim_documents uses to
    attach anonymous sends). Sessions, fields, and audit events go
    with each document through their cascade deletes, and field files
    (drawn signatures, witness photos) are removed from storage
    alongside the document files. Documents owned by OTHER accounts -
    including ones where this account only signed - are untouched, so
    a counterparty's sealed-document audit chain survives.
    """
    from apps.signing.models import Document

    # Owner-less documents keyed by this email address are included
    # only for a verified address (#309) - the same proof claiming
    # requires, so an unverified account cannot delete another
    # sender's documents by registering their address.
    owned = Q(owner=account)
    if account.email_verified:
        owned |= Q(owner__isnull=True, sender_email__iexact=account.email)
    docs = Document.objects.filter(owned)
    for doc in docs:
        for field in doc.fields.all():
            if field.value_file:
                field.value_file.delete(save=False)
        if doc.original_file:
            doc.original_file.delete(save=False)
        if doc.signed_file:
            doc.signed_file.delete(save=False)
        _delete_session_evidence_files(doc.sessions.values_list("id", flat=True))
        doc.delete()
    if account.brand_logo:
        account.brand_logo.delete(save=False)


@api_view(["GET", "PATCH", "DELETE"])
@permission_classes([IsAuthenticated])
def me(request):
    if request.method == "DELETE":
        # Close the account: stop billing first, then remove the
        # account and its stored documents and files. The Stripe
        # cancel runs before the delete so a failed cancel leaves the
        # account intact instead of stranding a live subscription.
        stripe_error = _cancel_stripe_subscription(request.user)
        if stripe_error:
            return _error(
                f"could not cancel the subscription: {stripe_error}",
                status.HTTP_502_BAD_GATEWAY,
            )
        account_id = request.user.id
        with transaction.atomic():
            _delete_owned_documents(request.user)
            request.user.delete()
        log_security_event("account.deleted", account_id, request)
        return Response(status=status.HTTP_204_NO_CONTENT)
    if request.method == "PATCH":
        # Self-service settings: signing alerts opt-out/in, and the
        # account name. Only the fields present are changed; an empty
        # name clears the stored name.
        update_fields = []
        if "alerts_enabled" in request.data:
            if not isinstance(request.data["alerts_enabled"], bool):
                return _error("alerts_enabled must be a boolean")
            request.user.alerts_enabled = request.data["alerts_enabled"]
            update_fields.append("alerts_enabled")
        if "name" in request.data:
            cleaned = _clean_name(request.data.get("name"))
            if cleaned is None:
                return _error("name must be at most 120 characters")
            request.user.name = cleaned
            update_fields.append("name")
        if update_fields:
            request.user.save(update_fields=update_fields)
    return Response(_account_payload(request.user))


# ---------------------------------------------------------------------------
# Two-step authentication (#264): TOTP setup, recovery codes, disable.
# Managed here, under the account's session/token auth - never under
# an API key, so a leaked key cannot change the account's second
# factor. The TOTP secret is stored encrypted (see two_step); the
# plaintext secret and recovery codes are shown once, at creation.
# ---------------------------------------------------------------------------


def _mint_recovery_codes(account):
    """Replace the account's recovery codes with a fresh set.
    Returns the plaintext codes - shown once, never stored."""
    codes = new_recovery_codes()
    RecoveryCode.objects.filter(account=account).delete()
    RecoveryCode.objects.bulk_create(
        [
            RecoveryCode(account=account, code_hash=hash_recovery_code(c))
            for c in codes
        ]
    )
    return codes


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def two_step_setup(request):
    """Start two-step setup: mint a TOTP secret and hold it as the
    pending secret until the account proves it by entering a valid
    code (two_step_confirm). The secret and otpauth:// URI are
    returned for the authenticator app (QR code or manual entry).
    Starting setup again replaces the pending secret."""
    account = request.user
    if account.two_step_enabled:
        return _error("two-step authentication is already enabled", 409)
    secret = new_totp_secret()
    account.totp_pending_secret = encrypt_totp_secret(secret)
    account.save(update_fields=["totp_pending_secret"])
    return Response(
        {"secret": secret, "otpauth_url": provisioning_uri(secret, account.email)}
    )


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def two_step_confirm(request):
    """Finish setup: a valid TOTP code for the pending secret enables
    two-step and mints the recovery codes, returned once. A wrong
    code leaves setup in progress - the account retries with the
    same secret."""
    account = request.user
    if account.two_step_enabled:
        return _error("two-step authentication is already enabled", 409)
    if not account.totp_pending_secret:
        return _error("no two-step setup in progress - start setup first")
    code = request.data.get("code") or ""
    try:
        secret = decrypt_totp_secret(account.totp_pending_secret)
    except ValueError:
        return _error("setup could not be completed - start setup again")
    # Setup confirmation proves possession of the pending secret,
    # which the setup endpoint just showed this session - a wrong
    # code here is not a guess against a stored factor, so it does
    # not count toward the failure counter. The accepted timestep
    # is recorded, though: the confirmation code is spent and
    # cannot be replayed at the next sign-in (#365).
    timestep = matched_totp_timestep(secret, code)
    if timestep is None:
        return _error("invalid verification code", 401)
    with transaction.atomic():
        codes = _mint_recovery_codes(account)
        account.two_step_enabled = True
        account.totp_secret = account.totp_pending_secret
        account.totp_pending_secret = ""
        account.two_step_failed_attempts = 0
        account.two_step_last_failed_at = None
        account.two_step_locked_until = None
        account.two_step_last_used_timestep = timestep
        account.save(
            update_fields=[
                "two_step_enabled",
                "totp_secret",
                "totp_pending_secret",
                "two_step_failed_attempts",
                "two_step_last_failed_at",
                "two_step_locked_until",
                "two_step_last_used_timestep",
            ]
        )
    log_security_event("auth.two_step_enabled", account.id, request)
    return Response({"recovery_codes": codes})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def two_step_disable(request):
    """Disable two-step. Requires the second factor itself - a TOTP
    code, or a recovery code - so a stolen session token alone
    cannot strip the account's second factor. Verification goes
    through the same per-account counter, lockout, and replay
    tracking as sign-in (#365), so a stolen session cannot guess
    the factor either. All recovery codes are deleted with it."""
    account = request.user
    if not account.two_step_enabled:
        return _error("two-step authentication is not enabled", 409)
    code = request.data.get("code") or ""
    recovery_code = request.data.get("recovery_code") or ""
    if not code and not recovery_code:
        return _error("a verification code or recovery code is required")
    error = _second_factor_error(
        account,
        verify_second_factor(account, code=code, recovery_code=recovery_code),
        request,
    )
    if error is not None:
        return error
    with transaction.atomic():
        RecoveryCode.objects.filter(account=account).delete()
        account.two_step_enabled = False
        account.totp_secret = ""
        account.totp_pending_secret = ""
        # The factor is gone; its counter, lockout, and replay
        # record go with it, so a later setup starts clean.
        account.two_step_failed_attempts = 0
        account.two_step_last_failed_at = None
        account.two_step_locked_until = None
        account.two_step_last_used_timestep = None
        account.save(
            update_fields=[
                "two_step_enabled",
                "totp_secret",
                "totp_pending_secret",
                "two_step_failed_attempts",
                "two_step_last_failed_at",
                "two_step_locked_until",
                "two_step_last_used_timestep",
            ]
        )
    log_security_event("auth.two_step_disabled", account.id, request)
    return Response({"status": "two-step authentication disabled"})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def two_step_recovery_codes(request):
    """Mint a fresh set of recovery codes, replacing the old ones.
    Requires a current TOTP code - a recovery code cannot mint its
    own replacements. The code is verified under the same
    per-account counter, lockout, and replay tracking as sign-in
    (#365). The new codes are returned once."""
    account = request.user
    if not account.two_step_enabled:
        return _error("two-step authentication is not enabled", 409)
    code = request.data.get("code") or ""
    error = _second_factor_error(
        account, verify_second_factor(account, code=code), request
    )
    if error is not None:
        return error
    codes = _mint_recovery_codes(account)
    return Response({"recovery_codes": codes})


# ---------------------------------------------------------------------------
# Public API keys (#260): the credentials for the versioned public API
# (/api/v1/). Managed here, under the account's session/token auth -
# never under the API key itself, so a leaked key cannot mint more
# keys. The raw key is returned only at creation (and rotation); list
# payloads carry the prefix only, and the hash is never exposed.
# ---------------------------------------------------------------------------


def _api_key_payload(key: ApiKey, raw_key: str | None = None) -> dict:
    payload = {
        "id": str(key.id),
        "name": key.name,
        "key_prefix": key.key_prefix,
        "last_used_at": key.last_used_at,
        "revoked_at": key.revoked_at,
        "created_at": key.created_at,
    }
    if raw_key is not None:
        payload["key"] = raw_key
    return payload


def _clean_key_name(value) -> str | None:
    """A key name, stripped, or None when it is not usable. Rejects
    control characters (they break logs and list displays) and
    overlong values rather than truncating."""
    if not isinstance(value, str):
        return None
    name = value.strip()
    if not name or len(name) > 120 or _has_control_chars(name):
        return None
    return name


def _owned_api_key(request, key_id):
    """This account's key, or None. A key belonging to another
    account answers the same 404 as a missing one, so key ids never
    leak across accounts."""
    try:
        return ApiKey.objects.get(pk=key_id, account=request.user)
    except (ApiKey.DoesNotExist, ValueError, TypeError):
        return None


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def api_keys(request):
    if request.method == "GET":
        keys = ApiKey.objects.filter(account=request.user)
        return Response([_api_key_payload(k) for k in keys])

    name = _clean_key_name(request.data.get("name"))
    if name is None:
        return _error("name is required (at most 120 characters)")
    active = ApiKey.objects.filter(
        account=request.user, revoked_at__isnull=True
    ).count()
    if active >= ApiKey.MAX_ACTIVE_PER_ACCOUNT:
        return _error(
            f"at most {ApiKey.MAX_ACTIVE_PER_ACCOUNT} active API keys - "
            "revoke one to create another",
            409,
        )
    key, raw_key = ApiKey.generate(request.user, name)
    log_security_event(
        "api_key.created", request.user.id, request, api_key_id=str(key.id)
    )
    return Response(
        _api_key_payload(key, raw_key), status=status.HTTP_201_CREATED
    )


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def api_key_revoke(request, key_id):
    key = _owned_api_key(request, key_id)
    if key is None:
        return _error("API key not found", 404)
    if key.revoked_at is not None:
        return _error("API key is already revoked", 409)
    key.revoked_at = timezone.now()
    key.save(update_fields=["revoked_at"])
    log_security_event(
        "api_key.revoked", request.user.id, request, api_key_id=str(key.id)
    )
    return Response(_api_key_payload(key))


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def api_key_rotate(request, key_id):
    """Rotation (#260): revoke the old key and mint a replacement
    with the same name, in one call. The new raw key is returned
    once, like at creation; the old key stops working immediately.
    A revoked key cannot be rotated - create a fresh one instead."""
    key = _owned_api_key(request, key_id)
    if key is None:
        return _error("API key not found", 404)
    if key.revoked_at is not None:
        return _error("a revoked API key cannot be rotated", 409)
    with transaction.atomic():
        key.revoked_at = timezone.now()
        key.save(update_fields=["revoked_at"])
        new_key, raw_key = ApiKey.generate(request.user, key.name)
    log_security_event(
        "api_key.rotated",
        request.user.id,
        request,
        api_key_id=str(new_key.id),
        replaced_api_key_id=str(key.id),
    )
    return Response(_api_key_payload(new_key, raw_key), status=201)


@api_view(["POST"])
@permission_classes([AllowAny])
@authentication_classes([])
def password_reset(request):
    """Email a reset link. Always 200 - never reveal whether the email exists."""
    email = (request.data.get("email") or "").strip().lower()
    # Reset-mail flooding guard (#331): caps per client
    # address-plus-email and per email. A capped request answers the
    # same 200 and sends nothing, so the limit reveals nothing about
    # whether the account exists.
    ip_hit = _rate_limit_hit(
        f"password-reset:{client_ip(request)}:{email}",
        settings.PASSWORD_RESET_MAX_PER_IP_EMAIL,
        settings.PASSWORD_RESET_RATE_WINDOW_SECONDS,
    )
    email_hit = _rate_limit_hit(
        f"password-reset-email:{email}",
        settings.PASSWORD_RESET_MAX_PER_EMAIL,
        settings.PASSWORD_RESET_RATE_WINDOW_SECONDS,
    )
    if ip_hit or email_hit:
        return Response({"status": "ok"})
    try:
        account = Account.objects.get(email=email, is_active=True)
    except Account.DoesNotExist:
        return Response({"status": "ok"})
    uid = urlsafe_base64_encode(force_bytes(str(account.pk)))
    token = _token_generator.make_token(account)
    reset_url = (
        f"{settings.FRONTEND_URL}/reset-password?uid={uid}&token={token}"
    )
    log_security_event(
        "auth.password_reset_requested", account.id, request
    )
    send_mail(
        "Reset your SignSeen password",
        f"Reset your password here (valid 24 hours):\n\n{reset_url}\n\n"
        "If you didn't ask for this, ignore this email.",
        settings.DEFAULT_FROM_EMAIL,
        [email],
        fail_silently=True,
    )
    return Response({"status": "ok"})


@api_view(["POST"])
@permission_classes([AllowAny])
@authentication_classes([])
def password_reset_confirm(request):
    uid = request.data.get("uid") or ""
    token = request.data.get("token") or ""
    password = request.data.get("password") or ""
    if len(password) < 10:
        return _error("password must be at least 10 characters")
    try:
        pk = force_str(urlsafe_base64_decode(uid))
        account = Account.objects.get(pk=pk, is_active=True)
    except (ValueError, Account.DoesNotExist):
        return _error("invalid or expired reset link")
    if not _token_generator.check_token(account, token):
        return _error("invalid or expired reset link")
    account.set_password(password)
    # The reset link proves control of the inbox (#309), so the
    # address is verified from here and its documents can claim.
    account.email_verified = True
    account.save(update_fields=["password", "email_verified"])
    # Invalidate existing API tokens on password change.
    Token.objects.filter(user=account).delete()
    _claim_documents(account)
    log_security_event(
        "auth.password_reset_confirmed", account.id, request
    )
    return Response({"status": "password updated"})


@api_view(["POST"])
@permission_classes([AllowAny])
@authentication_classes([])
def verify_email(request):
    """Complete email verification from the emailed link (#309).

    The signed token carries the account id and email address and
    expires after EMAIL_VERIFICATION_TIMEOUT_SECONDS. A valid token
    marks the address verified and claims its owner-less documents.
    An already verified account answers the same success, so a
    re-clicked link is harmless.
    """
    uid = request.data.get("uid") or ""
    token = request.data.get("token") or ""
    try:
        pk = force_str(urlsafe_base64_decode(uid))
        account = Account.objects.get(pk=pk, is_active=True)
        payload = signing.loads(
            token,
            salt=_VERIFICATION_SALT,
            max_age=settings.EMAIL_VERIFICATION_TIMEOUT_SECONDS,
        )
    except (
        ValueError,
        Account.DoesNotExist,
        signing.BadSignature,
        signing.SignatureExpired,
    ):
        return _error("invalid or expired verification link")
    if (
        not isinstance(payload, dict)
        or payload.get("uid") != str(account.pk)
        or payload.get("email") != account.email
    ):
        return _error("invalid or expired verification link")
    if not account.email_verified:
        account.email_verified = True
        account.save(update_fields=["email_verified"])
    _claim_documents(account)
    return Response({"status": "email verified"})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def resend_verification_email(request):
    """Resend the verification email to the signed-in account
    (#309). Rate-limited per account; an already verified account
    answers success without sending."""
    account = request.user
    if account.email_verified:
        return Response({"status": "email already verified"})
    key = f"verify-email-resend:{account.pk}"
    sent = cache.get(key, 0)
    if sent >= settings.EMAIL_VERIFICATION_RESEND_MAX:
        return _error(
            "too many verification emails - try again later", 429
        )
    cache.set(
        key,
        sent + 1,
        timeout=settings.EMAIL_VERIFICATION_RESEND_WINDOW_SECONDS,
    )
    _send_verification_email(account)
    return Response({"status": "verification email sent"})
