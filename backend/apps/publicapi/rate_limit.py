"""Per-key rate limits for the public API (#260).

Fixed windows in the cache, the same pattern as the verify limiter:
each key gets API_KEY_RATE_LIMIT_MINUTE requests per minute and
API_KEY_RATE_LIMIT_HOUR per hour. The decorator runs after DRF
authentication (request.auth is the ApiKey), and answers 429 in the
repo's {"error": ...} shape. Limits come from settings so a
deployment can raise them - and tests can lower them - without a
code change.
"""

import functools

from django.conf import settings
from django.core.cache import cache
from rest_framework import status
from rest_framework.response import Response


def api_key_rate_limited(view_func):
    @functools.wraps(view_func)
    def wrapped(request, *args, **kwargs):
        key = getattr(request, "auth", None)
        if key is None:
            return view_func(request, *args, **kwargs)
        for cache_key, limit, timeout in (
            (
                f"apikey:rl:{key.pk}:minute",
                settings.API_KEY_RATE_LIMIT_MINUTE,
                60,
            ),
            (
                f"apikey:rl:{key.pk}:hour",
                settings.API_KEY_RATE_LIMIT_HOUR,
                3600,
            ),
        ):
            try:
                count = cache.incr(cache_key)
            except ValueError:
                # First request in this window.
                cache.set(cache_key, 1, timeout=timeout)
                count = 1
            if count > limit:
                return Response(
                    {"error": "API rate limit exceeded - try again later"},
                    status=status.HTTP_429_TOO_MANY_REQUESTS,
                )
        return view_func(request, *args, **kwargs)

    return wrapped
