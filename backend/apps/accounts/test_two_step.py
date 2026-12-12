"""Tests for two-step authentication (#264).

TOTP setup/confirm, sign-in enforcement (password and Google),
recovery codes (sign-in, disable, regeneration), disable rules,
challenge attempt limits, the per-account second-factor failure
counter, lockout, and TOTP replay tracking (#365), and the API-key
auth path staying independent of two-step.
"""

import time
from datetime import timedelta

import pyotp
import pytest
from django.core.cache import cache
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.accounts.models import Account, ApiKey, RecoveryCode

PASSWORD = "longpassword1"


def _make_account(email="a@example.com"):
    return Account.objects.create_user(email=email, password=PASSWORD)


def _auth_client(account):
    """An APIClient authed as this account (via a DRF token)."""
    client = APIClient()
    token, _ = Token.objects.get_or_create(user=account)
    client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
    return client


def _enable_two_step(client):
    """Run setup + confirm for the authed account. Returns
    (secret, recovery_codes).

    Confirmation spends the timestep it accepts (#365), so confirm
    with the previous timestep's code (inside the accepted window)
    and leave the current code fresh for the sign-in or management
    action under test."""
    setup = client.post("/api/auth/two-step/setup/", {}, format="json")
    assert setup.status_code == 200
    secret = setup.json()["secret"]
    confirm = client.post(
        "/api/auth/two-step/confirm/",
        {"code": pyotp.TOTP(secret).at(time.time() - 30)},
        format="json",
    )
    assert confirm.status_code == 200
    return secret, confirm.json()["recovery_codes"]


def _wrong_code(secret):
    """A 6-digit code that is valid for no timestep in the accepted
    window, so a guess in a test is wrong by construction."""
    totp = pyotp.TOTP(secret)
    valid = {totp.at(time.time() + offset) for offset in (-30, 0, 30)}
    for candidate in ("000000", "111111", "222222", "333333"):
        if candidate not in valid:
            return candidate
    raise AssertionError("no wrong code candidate left")


def _login_challenge(email="a@example.com", password=PASSWORD):
    """Password login for a two-step account: returns the challenge
    token, asserting no session token was issued."""
    client = APIClient()
    response = client.post(
        "/api/auth/login/",
        {"email": email, "password": password},
        format="json",
    )
    assert response.status_code == 200
    body = response.json()
    assert body["two_step_required"] is True
    assert body["challenge_token"]
    assert "token" not in body
    return body["challenge_token"]


def _complete_login(challenge_token, **kwargs):
    client = APIClient()
    return client.post(
        "/api/auth/login/two-step/",
        {"challenge_token": challenge_token, **kwargs},
        format="json",
    )


# ---------------------------------------------------------------------------
# Setup / confirm
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_setup_returns_secret_and_otpauth_url():
    account = _make_account()
    client = _auth_client(account)
    response = client.post("/api/auth/two-step/setup/", {}, format="json")
    assert response.status_code == 200
    body = response.json()
    assert body["secret"]
    assert body["otpauth_url"].startswith("otpauth://totp/SignSeen:")
    assert "a%40example.com" in body["otpauth_url"]
    # The stored secret is encrypted, never the plaintext.
    account.refresh_from_db()
    assert account.totp_pending_secret
    assert account.totp_pending_secret != body["secret"]
    assert account.two_step_enabled is False


@pytest.mark.django_db
def test_confirm_wrong_code_fails_and_right_code_enables():
    account = _make_account()
    client = _auth_client(account)
    secret = client.post("/api/auth/two-step/setup/", {}, format="json").json()[
        "secret"
    ]
    bad = client.post(
        "/api/auth/two-step/confirm/", {"code": "000000"}, format="json"
    )
    assert bad.status_code == 401
    account.refresh_from_db()
    assert account.two_step_enabled is False

    good = client.post(
        "/api/auth/two-step/confirm/",
        {"code": pyotp.TOTP(secret).now()},
        format="json",
    )
    assert good.status_code == 200
    codes = good.json()["recovery_codes"]
    assert len(codes) == 10
    assert len(set(codes)) == 10
    account.refresh_from_db()
    assert account.two_step_enabled is True
    assert account.totp_secret
    assert account.totp_pending_secret == ""
    assert RecoveryCode.objects.filter(account=account).count() == 10
    # Only hashes are stored - no plaintext code in the database.
    stored_hashes = set(
        RecoveryCode.objects.filter(account=account).values_list(
            "code_hash", flat=True
        )
    )
    assert not stored_hashes.intersection(codes)


@pytest.mark.django_db
def test_confirm_without_setup_is_rejected():
    client = _auth_client(_make_account())
    response = client.post(
        "/api/auth/two-step/confirm/", {"code": "123456"}, format="json"
    )
    assert response.status_code == 400


@pytest.mark.django_db
def test_setup_when_already_enabled_is_rejected():
    account = _make_account()
    client = _auth_client(account)
    _enable_two_step(client)
    assert client.post("/api/auth/two-step/setup/", {}, format="json").status_code == 409
    assert (
        client.post(
            "/api/auth/two-step/confirm/", {"code": "123456"}, format="json"
        ).status_code
        == 409
    )


@pytest.mark.django_db
def test_me_reports_two_step_enabled():
    account = _make_account()
    client = _auth_client(account)
    assert client.get("/api/auth/me/").json()["two_step_enabled"] is False
    _enable_two_step(client)
    assert client.get("/api/auth/me/").json()["two_step_enabled"] is True


# ---------------------------------------------------------------------------
# Sign-in enforcement
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_login_without_two_step_is_unchanged():
    _make_account()
    client = APIClient()
    response = client.post(
        "/api/auth/login/",
        {"email": "a@example.com", "password": PASSWORD},
        format="json",
    )
    assert response.status_code == 200
    assert response.json()["token"]
    assert response.json()["account"]["two_step_enabled"] is False


@pytest.mark.django_db
def test_login_with_two_step_needs_code_then_issues_token():
    account = _make_account()
    client = _auth_client(account)
    secret, _ = _enable_two_step(client)
    challenge = _login_challenge()
    response = _complete_login(challenge, code=pyotp.TOTP(secret).now())
    assert response.status_code == 200
    assert response.json()["token"]
    assert response.json()["account"]["two_step_enabled"] is True


@pytest.mark.django_db
def test_login_with_wrong_code_fails_and_challenge_survives():
    account = _make_account()
    client = _auth_client(account)
    secret, _ = _enable_two_step(client)
    challenge = _login_challenge()
    assert _complete_login(challenge, code="000000").status_code == 401
    # The same challenge still accepts the right code afterwards.
    assert (
        _complete_login(challenge, code=pyotp.TOTP(secret).now()).status_code
        == 200
    )


@pytest.mark.django_db
def test_login_with_recovery_code_works_once():
    account = _make_account()
    client = _auth_client(account)
    _, codes = _enable_two_step(client)
    challenge = _login_challenge()
    good = _complete_login(challenge, recovery_code=codes[0])
    assert good.status_code == 200
    assert good.json()["token"]
    assert (
        RecoveryCode.objects.filter(
            account=account, used_at__isnull=False
        ).count()
        == 1
    )
    # The same code cannot be reused for another sign-in.
    challenge2 = _login_challenge()
    assert (
        _complete_login(challenge2, recovery_code=codes[0]).status_code == 401
    )
    # ...but a different unused code still works.
    assert (
        _complete_login(challenge2, recovery_code=codes[1]).status_code == 200
    )


@pytest.mark.django_db
def test_login_two_step_requires_a_code():
    account = _make_account()
    client = _auth_client(account)
    _enable_two_step(client)
    challenge = _login_challenge()
    assert _complete_login(challenge).status_code == 400


@pytest.mark.django_db
def test_login_two_step_rejects_unknown_challenge():
    assert (
        _complete_login("not-a-real-challenge", code="123456").status_code
        == 401
    )


@pytest.mark.django_db
def test_challenge_expires_when_cache_is_cleared():
    account = _make_account()
    client = _auth_client(account)
    secret, _ = _enable_two_step(client)
    challenge = _login_challenge()
    cache.clear()
    assert (
        _complete_login(challenge, code=pyotp.TOTP(secret).now()).status_code
        == 401
    )


@pytest.mark.django_db
def test_challenge_allows_five_attempts_then_invalidates(settings):
    settings.TWO_STEP_MAX_CHALLENGE_ATTEMPTS = 5
    account = _make_account()
    client = _auth_client(account)
    secret, _ = _enable_two_step(client)
    challenge = _login_challenge()
    for _ in range(5):
        assert _complete_login(challenge, code="000000").status_code == 401
    # The sixth attempt - even with the right code - is refused:
    # the sign-in must start over from the password.
    assert (
        _complete_login(challenge, code=pyotp.TOTP(secret).now()).status_code
        == 401
    )
    assert _complete_login(challenge, code="000000").json()["error"].startswith(
        "invalid or expired"
    )


@pytest.mark.django_db
def test_challenge_token_is_single_use_after_success():
    account = _make_account()
    client = _auth_client(account)
    secret, _ = _enable_two_step(client)
    challenge = _login_challenge()
    assert (
        _complete_login(challenge, code=pyotp.TOTP(secret).now()).status_code
        == 200
    )
    assert (
        _complete_login(challenge, code=pyotp.TOTP(secret).now()).status_code
        == 401
    )


# ---------------------------------------------------------------------------
# Google sign-in
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_google_login_with_two_step_returns_challenge(settings, monkeypatch):
    settings.GOOGLE_OAUTH_CLIENT_ID = "client-123"
    monkeypatch.setattr(
        "apps.accounts.views.verify_google_id_token",
        lambda token: {"email": "a@example.com", "name": "A User"},
    )
    account = _make_account()
    client = _auth_client(account)
    secret, _ = _enable_two_step(client)
    response = APIClient().post(
        "/api/auth/google/", {"id_token": "fake-token"}, format="json"
    )
    assert response.status_code == 200
    body = response.json()
    assert body["two_step_required"] is True
    assert "token" not in body
    good = _complete_login(
        body["challenge_token"], code=pyotp.TOTP(secret).now()
    )
    assert good.status_code == 200
    assert good.json()["token"]


# ---------------------------------------------------------------------------
# Disable
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_disable_requires_a_second_factor():
    account = _make_account()
    client = _auth_client(account)
    _enable_two_step(client)
    assert client.post("/api/auth/two-step/disable/", {}, format="json").status_code == 400
    assert (
        client.post(
            "/api/auth/two-step/disable/", {"code": "000000"}, format="json"
        ).status_code
        == 401
    )
    account.refresh_from_db()
    assert account.two_step_enabled is True


@pytest.mark.django_db
def test_disable_with_totp_code_clears_everything():
    account = _make_account()
    client = _auth_client(account)
    secret, _ = _enable_two_step(client)
    response = client.post(
        "/api/auth/two-step/disable/",
        {"code": pyotp.TOTP(secret).now()},
        format="json",
    )
    assert response.status_code == 200
    account.refresh_from_db()
    assert account.two_step_enabled is False
    assert account.totp_secret == ""
    assert RecoveryCode.objects.filter(account=account).count() == 0
    # Sign-in is back to password-only.
    login = APIClient().post(
        "/api/auth/login/",
        {"email": "a@example.com", "password": PASSWORD},
        format="json",
    )
    assert login.status_code == 200
    assert login.json()["token"]


@pytest.mark.django_db
def test_disable_with_recovery_code():
    account = _make_account()
    client = _auth_client(account)
    _, codes = _enable_two_step(client)
    response = client.post(
        "/api/auth/two-step/disable/",
        {"recovery_code": codes[3]},
        format="json",
    )
    assert response.status_code == 200
    account.refresh_from_db()
    assert account.two_step_enabled is False


@pytest.mark.django_db
def test_disable_when_not_enabled_is_rejected():
    client = _auth_client(_make_account())
    assert (
        client.post(
            "/api/auth/two-step/disable/", {"code": "123456"}, format="json"
        ).status_code
        == 409
    )


# ---------------------------------------------------------------------------
# Recovery code regeneration
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_regenerate_recovery_codes_replaces_old_ones():
    account = _make_account()
    client = _auth_client(account)
    secret, old_codes = _enable_two_step(client)
    assert (
        client.post(
            "/api/auth/two-step/recovery-codes/",
            {"code": "000000"},
            format="json",
        ).status_code
        == 401
    )
    response = client.post(
        "/api/auth/two-step/recovery-codes/",
        {"code": pyotp.TOTP(secret).now()},
        format="json",
    )
    assert response.status_code == 200
    new_codes = response.json()["recovery_codes"]
    assert len(new_codes) == 10
    assert not set(new_codes).intersection(old_codes)
    # An old code no longer signs in; a new one does.
    challenge = _login_challenge()
    assert (
        _complete_login(challenge, recovery_code=old_codes[0]).status_code
        == 401
    )
    assert (
        _complete_login(challenge, recovery_code=new_codes[0]).status_code
        == 200
    )


@pytest.mark.django_db
def test_regenerate_when_not_enabled_is_rejected():
    client = _auth_client(_make_account())
    assert (
        client.post(
            "/api/auth/two-step/recovery-codes/",
            {"code": "123456"},
            format="json",
        ).status_code
        == 409
    )



# ---------------------------------------------------------------------------
# Per-account failure counter, lockout, and replay tracking (#365)
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_looping_fresh_challenges_hits_per_account_lockout(settings, monkeypatch):
    """The per-challenge limit is not the guessing bound: each
    correct password mints a fresh challenge, so failures must
    accumulate per account across challenges until the lockout
    engages - and then every first-factor path refuses."""
    settings.TWO_STEP_MAX_CHALLENGE_ATTEMPTS = 5
    settings.TWO_STEP_MAX_FAILED_ATTEMPTS = 10
    settings.TWO_STEP_LOCKOUT_SECONDS = 900
    settings.GOOGLE_OAUTH_CLIENT_ID = "client-123"
    monkeypatch.setattr(
        "apps.accounts.views.verify_google_id_token",
        lambda token: {"email": "loop@example.com", "name": "A User"},
    )
    account = _make_account(email="loop@example.com")
    client = _auth_client(account)
    secret, codes = _enable_two_step(client)
    wrong = _wrong_code(secret)
    # Challenges minted before the lockout engages, held back to
    # prove redemption is gated too, not just issuance.
    held_for_totp = _login_challenge(email="loop@example.com")
    held_for_recovery = _login_challenge(email="loop@example.com")
    # Two full challenges of wrong guesses: 10 failures. Every
    # fresh password sign-in between them succeeds as a first
    # factor and must not clear the second-factor counter.
    for _ in range(2):
        challenge = _login_challenge(email="loop@example.com")
        for _ in range(5):
            assert _complete_login(challenge, code=wrong).status_code == 401
    account.refresh_from_db()
    assert account.two_step_failed_attempts == 10
    assert account.two_step_locked_until > timezone.now()
    # A correct password no longer mints a challenge.
    login = APIClient().post(
        "/api/auth/login/",
        {"email": "loop@example.com", "password": PASSWORD},
        format="json",
    )
    assert login.status_code == 429
    assert "challenge_token" not in login.json()
    assert "token" not in login.json()
    # Google sign-in is gated the same way.
    google = APIClient().post(
        "/api/auth/google/", {"id_token": "fake-token"}, format="json"
    )
    assert google.status_code == 429
    assert "challenge_token" not in google.json()
    # A challenge minted before the lockout cannot redeem during
    # it, even with the correct code - and a recovery code
    # presented during the lockout is not spent.
    assert (
        _complete_login(
            held_for_totp, code=pyotp.TOTP(secret).now()
        ).status_code
        == 429
    )
    assert (
        _complete_login(held_for_recovery, recovery_code=codes[0]).status_code
        == 429
    )
    assert (
        RecoveryCode.objects.filter(
            account=account, used_at__isnull=False
        ).count()
        == 0
    )


@pytest.mark.django_db
def test_totp_code_replay_is_rejected():
    account = _make_account(email="replay@example.com")
    client = _auth_client(account)
    secret, _ = _enable_two_step(client)
    code = pyotp.TOTP(secret).now()
    challenge = _login_challenge(email="replay@example.com")
    assert _complete_login(challenge, code=code).status_code == 200
    # The same code, still inside its validity window, on a fresh
    # challenge: rejected as a replay, and the replay counts as a
    # failed attempt.
    challenge2 = _login_challenge(email="replay@example.com")
    assert _complete_login(challenge2, code=code).status_code == 401
    # A non-string code is a wrong code, not a server error.
    assert _complete_login(challenge2, code=123456).status_code == 401
    account.refresh_from_db()
    assert account.two_step_failed_attempts == 2
    # The next timestep's code is a fresh code and signs in, which
    # also clears the failure the replay recorded.
    next_code = pyotp.TOTP(secret).at(time.time() + 30)
    assert _complete_login(challenge2, code=next_code).status_code == 200
    account.refresh_from_db()
    assert account.two_step_failed_attempts == 0


@pytest.mark.django_db
def test_successful_second_factor_clears_failure_counter(settings):
    settings.TWO_STEP_MAX_FAILED_ATTEMPTS = 5
    account = _make_account(email="clears@example.com")
    client = _auth_client(account)
    secret, _ = _enable_two_step(client)
    wrong = _wrong_code(secret)
    challenge = _login_challenge(email="clears@example.com")
    for _ in range(4):
        assert _complete_login(challenge, code=wrong).status_code == 401
    assert (
        _complete_login(challenge, code=pyotp.TOTP(secret).now()).status_code
        == 200
    )
    account.refresh_from_db()
    assert account.two_step_failed_attempts == 0
    assert account.two_step_locked_until is None
    # Four more failures after the success do not lock: without
    # the reset, the first of them would have reached the cap.
    challenge2 = _login_challenge(email="clears@example.com")
    for _ in range(4):
        assert _complete_login(challenge2, code=wrong).status_code == 401
    next_code = pyotp.TOTP(secret).at(time.time() + 30)
    assert _complete_login(challenge2, code=next_code).status_code == 200


@pytest.mark.django_db
def test_lockout_expiry_allows_sign_in_again(settings):
    settings.TWO_STEP_MAX_FAILED_ATTEMPTS = 5
    settings.TWO_STEP_LOCKOUT_SECONDS = 900
    account = _make_account(email="expiry@example.com")
    client = _auth_client(account)
    secret, _ = _enable_two_step(client)
    wrong = _wrong_code(secret)
    challenge = _login_challenge(email="expiry@example.com")
    for _ in range(5):
        assert _complete_login(challenge, code=wrong).status_code == 401
    login = APIClient().post(
        "/api/auth/login/",
        {"email": "expiry@example.com", "password": PASSWORD},
        format="json",
    )
    assert login.status_code == 429
    # The window lapses.
    Account.objects.filter(pk=account.pk).update(
        two_step_locked_until=timezone.now() - timedelta(seconds=1)
    )
    challenge2 = _login_challenge(email="expiry@example.com")
    assert (
        _complete_login(challenge2, code=pyotp.TOTP(secret).now()).status_code
        == 200
    )
    account.refresh_from_db()
    assert account.two_step_failed_attempts == 0
    assert account.two_step_locked_until is None


@pytest.mark.django_db
def test_stale_failures_decay_instead_of_accumulating(settings):
    """Isolated typos older than the lockout window do not add up
    to a lockout."""
    settings.TWO_STEP_MAX_FAILED_ATTEMPTS = 5
    settings.TWO_STEP_LOCKOUT_SECONDS = 900
    account = _make_account(email="decay@example.com")
    client = _auth_client(account)
    secret, _ = _enable_two_step(client)
    wrong = _wrong_code(secret)
    challenge = _login_challenge(email="decay@example.com")
    for _ in range(4):
        assert _complete_login(challenge, code=wrong).status_code == 401
    Account.objects.filter(pk=account.pk).update(
        two_step_last_failed_at=timezone.now() - timedelta(seconds=901)
    )
    challenge2 = _login_challenge(email="decay@example.com")
    for _ in range(4):
        assert _complete_login(challenge2, code=wrong).status_code == 401
    assert (
        _complete_login(challenge2, code=pyotp.TOTP(secret).now()).status_code
        == 200
    )


@pytest.mark.django_db
def test_disable_and_regenerate_are_gated_by_the_same_counter(settings):
    """A stolen session token cannot guess the second factor at
    the management endpoints either: failures there count toward
    the same lockout, and the lockout refuses even the right code
    there."""
    settings.TWO_STEP_MAX_FAILED_ATTEMPTS = 5
    account = _make_account(email="mgmt@example.com")
    client = _auth_client(account)
    secret, _ = _enable_two_step(client)
    wrong = _wrong_code(secret)
    for _ in range(3):
        assert (
            client.post(
                "/api/auth/two-step/disable/", {"code": wrong}, format="json"
            ).status_code
            == 401
        )
    for _ in range(2):
        assert (
            client.post(
                "/api/auth/two-step/recovery-codes/",
                {"code": wrong},
                format="json",
            ).status_code
            == 401
        )
    account.refresh_from_db()
    assert account.two_step_locked_until > timezone.now()
    assert (
        client.post(
            "/api/auth/two-step/disable/",
            {"code": pyotp.TOTP(secret).now()},
            format="json",
        ).status_code
        == 429
    )
    account.refresh_from_db()
    assert account.two_step_enabled is True


# ---------------------------------------------------------------------------
# API-key auth is a separate path and must not require TOTP (#260).
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_api_key_auth_works_with_two_step_enabled():
    account = _make_account()
    client = _auth_client(account)
    _enable_two_step(client)
    _, raw_key = ApiKey.generate(account, "ci")
    api = APIClient()
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {raw_key}")
    response = api.get("/api/v1/documents/")
    assert response.status_code == 200
