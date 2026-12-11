"""Regression tests for blank env values crashing settings import (#49).

PR #46's compose passthrough set PREMIUM_STORAGE_BYTES to an empty
string on staging; int(os.environ.get(...)) only falls back when the
variable is ABSENT, so int('') raised ValueError at settings import
and the api container crash-looped. _env_int treats blank as unset.
"""

import os
import subprocess
import sys

import pytest

from config.settings import _env_int

INT_ENV_VARS = [
    "PREMIUM_STORAGE_BYTES",
    "EMAIL_PORT",
    "DJANGO_HSTS_SECONDS",
    "BILLING_SUSPENSION_DAYS",
    "BILLING_PURGE_DAYS",
    "LOGIN_MAX_FAILED_ATTEMPTS",
    "LOGIN_FAILURE_WINDOW_SECONDS",
]


def test_missing_returns_default(monkeypatch):
    monkeypatch.delenv("SS_TEST_INT", raising=False)
    assert _env_int("SS_TEST_INT", 42) == 42


def test_blank_returns_default(monkeypatch):
    monkeypatch.setenv("SS_TEST_INT", "")
    assert _env_int("SS_TEST_INT", 42) == 42
    monkeypatch.setenv("SS_TEST_INT", "   ")
    assert _env_int("SS_TEST_INT", 42) == 42


def test_value_is_parsed(monkeypatch):
    monkeypatch.setenv("SS_TEST_INT", "123")
    assert _env_int("SS_TEST_INT", 42) == 123


def test_garbage_still_raises(monkeypatch):
    # Fail loud on a real misconfiguration; only blank means unset.
    monkeypatch.setenv("SS_TEST_INT", "abc")
    with pytest.raises(ValueError):
        _env_int("SS_TEST_INT", 42)


def test_settings_import_with_blank_int_env_vars():
    """The exact staging crash: every int-parsed variable set to ''."""
    env = dict(os.environ, DJANGO_SETTINGS_MODULE="config.settings")
    env.pop("DATABASE_URL", None)
    for name in INT_ENV_VARS:
        env[name] = ""
    result = subprocess.run(
        [sys.executable, "-c", "import django; django.setup(); print('ok')"],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert "ok" in result.stdout


# --- Fail-closed production defaults (#313) ---------------------------------
#
# With DEBUG off the app refuses to start on a missing, placeholder,
# or short secret, or on a wildcard host list. Each case imports
# settings in a subprocess, exactly as a container start would.

GOOD_SECRET = "x" * 50


def _import_settings(env_overrides):
    env = dict(os.environ, DJANGO_SETTINGS_MODULE="config.settings")
    env.pop("DATABASE_URL", None)
    for name in (
        "DJANGO_DEBUG",
        "DJANGO_SECRET_KEY",
        "DJANGO_ALLOWED_HOSTS",
    ):
        env.pop(name, None)
    env.update(env_overrides)
    return subprocess.run(
        [sys.executable, "-c", "import django; django.setup(); print('ok')"],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )


def test_debug_off_with_real_secret_and_hosts_starts():
    result = _import_settings(
        {
            "DJANGO_DEBUG": "0",
            "DJANGO_SECRET_KEY": GOOD_SECRET,
            "DJANGO_ALLOWED_HOSTS": "example.com,.example.org",
        }
    )
    assert result.returncode == 0, result.stderr
    assert "ok" in result.stdout


@pytest.mark.parametrize(
    "secret",
    [
        None,  # unset: the development default applies
        "",  # blank passthrough
        "dev-only-insecure-key",
        "dev-only-secret-key-change-me",
        "replace-with-a-generated-secret-before-deploying",
        "short-secret",
    ],
)
def test_debug_off_refuses_weak_or_placeholder_secret(secret):
    env = {"DJANGO_DEBUG": "0", "DJANGO_ALLOWED_HOSTS": "example.com"}
    if secret is not None:
        env["DJANGO_SECRET_KEY"] = secret
    result = _import_settings(env)
    assert result.returncode != 0
    assert "DJANGO_SECRET_KEY" in result.stderr


@pytest.mark.parametrize("hosts", [None, "", "*", "example.com,*"])
def test_debug_off_refuses_wildcard_or_missing_hosts(hosts):
    env = {"DJANGO_DEBUG": "0", "DJANGO_SECRET_KEY": GOOD_SECRET}
    if hosts is not None:
        env["DJANGO_ALLOWED_HOSTS"] = hosts
    result = _import_settings(env)
    assert result.returncode != 0
    assert "DJANGO_ALLOWED_HOSTS" in result.stderr


def test_local_development_stays_zero_config():
    # No DEBUG, secret, or hosts set at all: the development
    # defaults apply and the app starts.
    result = _import_settings({})
    assert result.returncode == 0, result.stderr
