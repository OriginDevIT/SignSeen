"""Shared test fixtures.

The cache holds rate-limit counters (login failures, signup and
password-reset caps, verification limits). The local-memory cache
survives the per-test database rollback, so without clearing it,
counters from earlier tests throttle later ones that reuse the
same email address and client address.
"""

import pytest
from django.core.cache import cache


@pytest.fixture(autouse=True)
def _clear_rate_limit_cache():
    cache.clear()
    yield
    cache.clear()
