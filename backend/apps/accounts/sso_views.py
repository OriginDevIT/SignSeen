"""Single sign-on endpoints (#263): provider list, authorization
redirect, callback.

The flow is a browser redirect flow, not a JSON API: the login page
links out to ``sso/login/``, the provider sends the browser back to
``sso/callback/``, and the callback redirects on to the frontend
callback page (``/login/sso``) carrying either a session token, a
two-step challenge token, or an error message in the URL fragment
(#334) - fragments stay in the browser, out of history-synced query
strings, proxy logs, and referrer headers. Tokens never appear
in a page body, and the error text is a short generic message - the
detail stays in the server log, so a failed sign-in never leaks
provider internals to the browser.
"""

import logging
import secrets
import urllib.parse

from django.conf import settings
from django.http import HttpResponseRedirect
from django.urls import reverse
from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from apps.core.authentication import issue_token
from apps.core.security_log import log_security_event

from .models import Account, SsoIdentity, SsoProvider
from .sso import (
    SsoError,
    build_authorization_url,
    discover_provider,
    enforcing_provider_for_email,
    exchange_code,
    new_pkce_pair,
    sign_state,
    unsign_state,
    verify_id_token,
)
from .two_step import issue_challenge, second_factor_locked
from .views import _adopt_verified_identity, _claim_documents, _clean_name, _error

log = logging.getLogger(__name__)


def _callback_url(request) -> str:
    """The absolute callback URL the provider redirects to. It must
    match the redirect URI registered at the provider exactly, so
    it is built from the incoming request - deployments behind a
    proxy need the proxy to pass the public host and scheme (see
    docs/single-sign-on.md)."""
    return request.build_absolute_uri(reverse("account-sso-callback"))


def _frontend_callback(**params) -> HttpResponseRedirect:
    """Redirect to the frontend SSO callback page with the given
    parameters (token, challenge_token, or error) in the URL
    fragment (#334), never the query string."""
    fragment = urllib.parse.urlencode(params)
    return HttpResponseRedirect(
        f"{settings.FRONTEND_URL}/login/sso#{fragment}"
    )


def _fail(message: str) -> HttpResponseRedirect:
    """A failed sign-in, as a redirect carrying a short generic
    message for the login page to show."""
    log.info("SSO sign-in failed: %s", message)
    return _frontend_callback(error=message)


@api_view(["GET"])
@permission_classes([AllowAny])
@authentication_classes([])
def sso_providers(request):
    """The active providers, for the login page's sign-in buttons.
    Public: name and domain only - no client id, no issuer detail
    beyond what the button needs."""
    providers = SsoProvider.objects.filter(is_active=True).order_by("name")
    return Response(
        [
            {"id": str(p.id), "name": p.name, "domain": p.domain}
            for p in providers
        ]
    )


@api_view(["GET"])
@permission_classes([AllowAny])
@authentication_classes([])
def sso_login(request):
    """Start sign-in with a provider: redirect the browser to the
    provider's authorization endpoint. State (provider, nonce, PKCE
    verifier) is signed and timestamped, so the callback can trust
    it without server-side storage."""
    try:
        provider = SsoProvider.objects.get(
            pk=request.GET.get("provider") or "", is_active=True
        )
    except (SsoProvider.DoesNotExist, ValueError, TypeError):
        return _error("unknown SSO provider", 404)
    try:
        discovery = discover_provider(provider)
        verifier, challenge = new_pkce_pair()
        nonce = secrets.token_urlsafe(16)
        state = sign_state(
            {
                "provider_id": str(provider.id),
                "nonce": nonce,
                "code_verifier": verifier,
            }
        )
        url = build_authorization_url(
            provider,
            discovery,
            _callback_url(request),
            state,
            nonce,
            challenge,
        )
    except SsoError as exc:
        log.warning("SSO start failed for provider %s: %s", provider.id, exc)
        return _error(
            "the identity provider could not be reached - try again later",
            status.HTTP_502_BAD_GATEWAY,
        )
    return HttpResponseRedirect(url)


@api_view(["GET"])
@permission_classes([AllowAny])
@authentication_classes([])
def sso_callback(request):
    """Finish sign-in: verify the provider's answer and resolve the
    account, then redirect to the frontend with a session token -
    or a two-step challenge token when the account has two-step on,
    exactly like password and Google sign-in."""
    if request.GET.get("error"):
        # The provider refused (access denied, consent cancelled):
        # nothing to verify, just send the user back to sign in
        # another way.
        return _fail("sign-in was cancelled at the identity provider")
    code = request.GET.get("code") or ""
    raw_state = request.GET.get("state") or ""
    if not code or not raw_state:
        return _fail("sign-in did not complete - try again")
    try:
        state = unsign_state(raw_state)
    except SsoError:
        return _fail("sign-in expired or was tampered with - try again")
    try:
        provider = SsoProvider.objects.get(
            pk=state.get("provider_id") or "", is_active=True
        )
    except (SsoProvider.DoesNotExist, ValueError, TypeError):
        return _fail("the identity provider is no longer available")
    try:
        discovery = discover_provider(provider)
        tokens = exchange_code(
            provider,
            discovery,
            code,
            state.get("code_verifier") or "",
            _callback_url(request),
        )
        identity = verify_id_token(
            provider, tokens["id_token"], nonce=state.get("nonce")
        )
    except SsoError as exc:
        log.warning(
            "SSO callback verification failed for provider %s: %s",
            provider.id,
            exc,
        )
        return _fail(
            "the identity provider response could not be verified - "
            "try again later"
        )
    account = _resolve_account(provider, identity)
    if isinstance(account, HttpResponseRedirect):
        return account
    _claim_documents(account)
    if account.two_step_enabled:
        # The per-account second-factor lockout (#365) gates this
        # path too: no challenge is minted while it is in force,
        # exactly like password and Google sign-in.
        if second_factor_locked(account):
            log_security_event("auth.two_step_lockout", account.id, request)
            return _fail(
                "too many failed verification attempts - try again later"
            )
        return _frontend_callback(
            challenge_token=issue_challenge(account.id)
        )
    token = issue_token(account)
    return _frontend_callback(token=token.key)


def _resolve_account(provider, identity):
    """The account for a verified identity, creating and linking as
    needed. Returns the account, or a failure redirect when the
    identity cannot be trusted to belong to one account:

    - A (provider, subject) link already exists: that account - but
      only when the provider still asserts the same email, so a
      provider user whose email was reassigned cannot take over
      another account.
    - No link, but an account with the email exists: link this
      provider identity to it (same account, no duplicate) - unless
      the account is already linked to a different subject at this
      provider, which means two provider users claim one email.
    - No account: create one with an unusable password (a password
      can be set later via password reset) and link it.
    - The email's domain enforces a different provider: refuse -
      enforcement is by domain, whichever way the user arrived.
    """
    email = identity["email"]
    enforcing = enforcing_provider_for_email(email)
    if enforcing is not None and enforcing.id != provider.id:
        return _fail(f"sign in with {enforcing.name} instead")
    linked = (
        SsoIdentity.objects.filter(provider=provider, subject=identity["subject"])
        .select_related("account")
        .first()
    )
    if linked is not None:
        if linked.account.email != email:
            return _fail(
                "the identity provider returned a different email for "
                "this account - contact support"
            )
        _adopt_verified_identity(linked.account)
        return linked.account
    account = Account.objects.filter(email=email).first()
    if account is not None:
        if SsoIdentity.objects.filter(provider=provider, account=account).exists():
            return _fail(
                "this account is already linked to a different identity "
                "at this provider - contact support"
            )
        SsoIdentity.objects.create(
            account=account, provider=provider, subject=identity["subject"]
        )
        log_security_event(
            "auth.sso_linked",
            account.id,
            provider_id=str(provider.id),
        )
        _adopt_verified_identity(account)
        return account
    name = _clean_name(identity.get("name")) or ""
    # The provider identity proves control of the address, so the
    # account starts verified (#309).
    account = Account.objects.create_user(
        email=email, name=name, email_verified=True
    )
    SsoIdentity.objects.create(
        account=account, provider=provider, subject=identity["subject"]
    )
    log_security_event(
        "auth.sso_linked", account.id, provider_id=str(provider.id)
    )
    return account
