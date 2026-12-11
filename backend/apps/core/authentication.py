"""Token authentication with expiry, plus optional-auth variants.

DRF's TokenAuthentication raises AuthenticationFailed for an unknown
token *before* permission checks run, so a stale token in a browser
(deleted server-side by logout elsewhere, a password reset, or a
database reset) 401s even public / optionally-authenticated endpoints.

- Token-addressed signer endpoints sidestep this by using
  ``authentication_classes([])``: possession of the signing token is
  the credential, and any sender Authorization header is ignored.
- Optionally-authenticated sender endpoints use
  OptionalTokenAuthentication: a valid token authenticates as usual,
  an invalid one degrades to anonymous instead of failing the request.
"""

from datetime import timedelta

from django.conf import settings
from django.utils import timezone
from rest_framework.authentication import TokenAuthentication, get_authorization_header
from rest_framework.authtoken.models import Token
from rest_framework.exceptions import AuthenticationFailed


def token_expired(token) -> bool:
    """True when the token is older than the configured maximum age
    (#337): absolute from creation, no sliding renewal, so a leaked
    token has a bounded useful life."""
    max_age = timedelta(seconds=settings.AUTH_TOKEN_MAX_AGE_SECONDS)
    return token.created + max_age <= timezone.now()


def issue_token(account):
    """The account's session token, minting a fresh one when the
    stored token has expired (#337). Sign-in paths use this instead
    of get_or_create, which would hand back the expired token and
    loop the client through immediate 401 answers."""
    token, _ = Token.objects.get_or_create(user=account)
    if token_expired(token):
        token.delete()
        token = Token.objects.create(user=account)
    return token


class ExpiringTokenAuthentication(TokenAuthentication):
    """DRF token authentication with a maximum token age (#337).
    An expired token is deleted and answers 401, exactly like an
    unknown one; logout and password reset still delete tokens
    outright, unchanged."""

    def authenticate_credentials(self, key):
        user, token = super().authenticate_credentials(key)
        if token_expired(token):
            token.delete()
            raise AuthenticationFailed("Token expired - sign in again.")
        return user, token


class OptionalTokenAuthentication(ExpiringTokenAuthentication):
    """TokenAuthentication that treats a bad token as anonymous.

    Returns None only when credentials were presented but invalid;
    valid tokens and session auth behave exactly as the defaults.
    """

    def authenticate(self, request):
        if not get_authorization_header(request):
            return None
        try:
            return super().authenticate(request)
        except AuthenticationFailed:
            return None
