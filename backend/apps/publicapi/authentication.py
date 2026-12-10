"""API-key authentication for the versioned public API (#260).

A key is presented as ``Authorization: Bearer ss_...`` or as an
``X-Api-Key: ss_...`` header. The lookup is by stored prefix, then a
constant-time hash comparison (see ApiKey.authenticate): an unknown,
revoked, or wrong key is remembered on the request and the view
answers the same generic 401, so no account detail ever leaks
through a failed key. The authenticated account is request.user; the
key itself rides on request.auth for rate limiting.

The failure is deliberately NOT raised as AuthenticationFailed:
DRF renders that as {"detail": ...}, and this API's error shape is
{"error": ...} everywhere - the view wrapper below turns the
remembered failure into the matching 401.
"""

from datetime import timedelta

from django.utils import timezone
from rest_framework.authentication import BaseAuthentication

from apps.accounts.models import ApiKey


def _touch_last_used(key):
    """Stamp last_used_at, at most once an hour per key: the field
    shows recent use in the dashboard without a write on every API
    call."""
    now = timezone.now()
    if key.last_used_at is None or (now - key.last_used_at) > timedelta(hours=1):
        ApiKey.objects.filter(pk=key.pk).update(last_used_at=now)
        key.last_used_at = now


class ApiKeyAuthentication(BaseAuthentication):
    def authenticate(self, request):
        raw_key = self._presented_key(request)
        if not raw_key:
            return None
        key = ApiKey.authenticate(raw_key)
        if key is None:
            # Remember the failure for the view (see the module
            # docstring): it answers the generic 401.
            request._api_key_invalid = True
            return None
        _touch_last_used(key)
        return (key.account, key)

    def authenticate_header(self, request):
        return "Bearer"

    @staticmethod
    def _presented_key(request):
        auth = request.META.get("HTTP_AUTHORIZATION", "")
        if auth:
            parts = auth.split(None, 1)
            if len(parts) == 2 and parts[0].lower() == "bearer":
                return parts[1].strip()
        header_key = request.META.get("HTTP_X_API_KEY", "").strip()
        return header_key or None
