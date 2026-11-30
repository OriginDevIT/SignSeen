"""Cache backend selection (issue #223).

The verify rate limiter and the login-failure counter both use Django's
cache, and production runs 2 gunicorn workers. With the default
per-process local-memory cache each worker counted on its own, so the
effective limits were doubled. When REDIS_URL is set the app must use
the shared Redis cache; without it (local runs, tests, CI) it must fall
back to local memory. The selection is checked in a subprocess so the
settings module is imported fresh with each environment.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from django.core.cache import caches
from django.test import override_settings

BACKEND_DIR = Path(__file__).resolve().parent.parent.parent


def _settings_backend(env_extra):
    env = dict(os.environ)
    env.pop("REDIS_URL", None)
    env.update(env_extra)
    env["DJANGO_SETTINGS_MODULE"] = "config.settings"
    env["PYTHONPATH"] = str(BACKEND_DIR)
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from django.conf import settings; "
            "print(settings.CACHES['default']['BACKEND'])",
        ],
        capture_output=True,
        text=True,
        env=env,
        cwd=BACKEND_DIR,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


@pytest.mark.django_db
class TestCacheBackendSelection:
    def test_without_redis_url_uses_local_memory_cache(self):
        assert (
            _settings_backend({})
            == "django.core.cache.backends.locmem.LocMemCache"
        )

    def test_with_redis_url_uses_shared_redis_cache(self):
        assert (
            _settings_backend({"REDIS_URL": "redis://redis:6379/0"})
            == "django_redis.cache.RedisCache"
        )

    def test_redis_cache_resolves_without_connecting(self):
        # django-redis connects lazily: building the cache object must
        # not touch the server, so this runs with no Redis present.
        with override_settings(
            CACHES={
                "default": {
                    "BACKEND": "django_redis.cache.RedisCache",
                    "LOCATION": "redis://redis:6379/0",
                    "OPTIONS": {
                        "CLIENT_CLASS": "django_redis.client.DefaultClient"
                    },
                }
            }
        ):
            assert (
                caches["default"].__class__.__module__
                == "django_redis.cache"
            )
