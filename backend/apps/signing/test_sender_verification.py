"""Sender identity verification (#370): an unverified sender cannot
send signing links naming an unproven originator address."""

import re
import threading
from datetime import timedelta
from unittest import mock

import pytest
from django.core import mail
from django.core.cache import cache
from django.db import connection, connections
from django.db.models.query import QuerySet
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import Account
from apps.signing.models import AuditEvent, Document, SigningSession
from apps.signing.tests import upload_draft, verify_sender


def _send(client, doc_id, token=None):
    headers = {"HTTP_X_DRAFT_TOKEN": token} if token else {}
    return client.post(
        f"/api/documents/{doc_id}/send/", {"sender_age_representation": True}, format="json", **headers
    )


def _request_code(client, doc_id, token):
    return client.post(
        f"/api/documents/{doc_id}/sender-verification/",
        {},
        format="json",
        HTTP_X_DRAFT_TOKEN=token,
    )


def _confirm(client, doc_id, token, code):
    return client.post(
        f"/api/documents/{doc_id}/sender-verification/confirm/",
        {"code": code},
        format="json",
        HTTP_X_DRAFT_TOKEN=token,
    )


def _code_from_outbox():
    return re.search(r"code is: (\d{6})", mail.outbox[-1].body).group(1)


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.mark.django_db
def test_unverified_anonymous_send_blocked_no_signer_email():
    client = APIClient()
    draft = upload_draft(client).json()
    response = _send(client, draft["id"], draft["draft_token"])
    assert response.status_code == 403
    assert response.json()["code"] == "sender_verification_required"
    assert SigningSession.objects.count() == 0
    assert mail.outbox == []
    assert Document.objects.get(pk=draft["id"]).status == "draft"


@pytest.mark.django_db
def test_correct_code_sends_and_records_audit_event():
    client = APIClient()
    draft = upload_draft(client).json()
    assert verify_sender(client, draft["id"], draft["draft_token"]).status_code == 200
    response = _send(client, draft["id"], draft["draft_token"])
    assert response.status_code == 201
    assert SigningSession.objects.count() == 1
    event = AuditEvent.objects.get(event_type="sender.email_verified")
    assert event.payload["method"] == "confirmation_code"
    assert event.payload["sender_email"] == "sender@example.com"


@pytest.mark.django_db
def test_wrong_expired_and_reused_codes_rejected():
    client = APIClient()
    draft = upload_draft(client).json()
    token = draft["draft_token"]
    assert _request_code(client, draft["id"], token).status_code == 200
    code = _code_from_outbox()
    wrong = "000000" if code != "000000" else "111111"
    assert _confirm(client, draft["id"], token, wrong).status_code == 400
    # Expire the real code: same generic rejection.
    Document.objects.filter(pk=draft["id"]).update(
        sender_verification_expires_at=timezone.now() - timedelta(seconds=1)
    )
    assert _confirm(client, draft["id"], token, code).status_code == 400
    # Fresh code confirms once; reuse after success sends nothing new
    # and the verified state is what carries the send.
    assert _request_code(client, draft["id"], token).status_code == 200
    code = _code_from_outbox()
    assert _confirm(client, draft["id"], token, code).status_code == 200
    doc = Document.objects.get(pk=draft["id"])
    assert doc.sender_verification_code_hash == ""
    assert _send(client, draft["id"], token).status_code == 201


@pytest.mark.django_db
def test_attempt_cap_burns_code():
    client = APIClient()
    draft = upload_draft(client).json()
    token = draft["draft_token"]
    _request_code(client, draft["id"], token)
    code = _code_from_outbox()
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(5):
        assert _confirm(client, draft["id"], token, wrong).status_code == 400
    # Even the correct code is dead now.
    assert _confirm(client, draft["id"], token, code).status_code == 400
    assert _send(client, draft["id"], token).status_code == 403


@pytest.mark.django_db
def test_sender_email_change_invalidates_verification():
    client = APIClient()
    draft = upload_draft(client).json()
    token = draft["draft_token"]
    assert verify_sender(client, draft["id"], token).status_code == 200
    response = client.patch(
        f"/api/documents/{draft['id']}/",
        {"sender_email": "other@example.com"},
        format="json",
        HTTP_X_DRAFT_TOKEN=token,
    )
    assert response.status_code == 200
    assert response.json()["sender_email_verified"] is False
    assert _send(client, draft["id"], token).status_code == 403


@pytest.mark.django_db
def test_verified_account_sends_without_code():
    account = Account.objects.create_user(
        email="owner@example.com",
        password="longpassword1",
        email_verified=True,
    )
    client = APIClient()
    token = client.post(
        "/api/auth/login/",
        {"email": account.email, "password": "longpassword1"},
        format="json",
    ).json()["token"]
    client.credentials(HTTP_AUTHORIZATION=f"Token {token}")
    draft = upload_draft(client, email="owner@example.com").json()
    mail.outbox.clear()
    response = client.post(
        f"/api/documents/{draft['id']}/send/", {"sender_age_representation": True}, format="json"
    )
    assert response.status_code == 201
    # Only the signer invite went out, no confirmation code.
    assert all("confirmation code" not in m.body for m in mail.outbox)


@pytest.mark.django_db
def test_unverified_account_cannot_bypass():
    account = Account.objects.create_user(
        email="owner@example.com", password="longpassword1"
    )
    client = APIClient()
    token = client.post(
        "/api/auth/login/",
        {"email": account.email, "password": "longpassword1"},
        format="json",
    ).json()["token"]
    client.credentials(HTTP_AUTHORIZATION=f"Token {token}")
    draft = upload_draft(client, email="owner@example.com").json()
    response = client.post(
        f"/api/documents/{draft['id']}/send/", {"sender_age_representation": True}, format="json"
    )
    assert response.status_code == 403
    assert response.json()["code"] == "sender_verification_required"


@pytest.mark.django_db
def test_code_requests_rate_limited():
    client = APIClient()
    draft = upload_draft(client).json()
    token = draft["draft_token"]
    for _ in range(5):
        assert _request_code(client, draft["id"], token).status_code == 200
    assert _request_code(client, draft["id"], token).status_code == 429


@pytest.mark.django_db
def test_code_bound_to_draft_and_address():
    client = APIClient()
    first = upload_draft(client, title="First").json()
    second = upload_draft(client, title="Second").json()
    _request_code(client, first["id"], first["draft_token"])
    code = _code_from_outbox()
    # The first draft's code does not confirm the second draft.
    _request_code(client, second["id"], second["draft_token"])
    assert (
        _confirm(client, second["id"], second["draft_token"], code).status_code
        == 400
    )


def _run_concurrently(fn, count):
    """Run fn(client) from `count` threads released together.

    fn returns a status code. Returns the list of status codes; a
    thread that raised records the exception instead. Each thread
    uses its own client and database connection, closed on exit.
    """
    barrier = threading.Barrier(count)
    results = []

    def worker():
        try:
            barrier.wait(timeout=30)
            results.append(fn(APIClient()))
        except Exception as exc:  # recorded, asserted on by caller
            results.append(exc)
        finally:
            connections.close_all()

    threads = [threading.Thread(target=worker) for _ in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert not any(thread.is_alive() for thread in threads)
    return results


# The threaded endpoint tests need real row locks. CI runs SQLite,
# where select_for_update is a no-op and a deferred transaction
# cannot upgrade its read lock while peers hold theirs, so parallel
# requests fail closed with "database table is locked" instead of
# serialising - the cap still cannot be bypassed, but the exact
# status-code accounting below only holds where row locks exist
# (Postgres, the compose/staging/production database). The
# lock-request spy test below guards the pattern in CI.
requires_row_locks = pytest.mark.skipif(
    connection.vendor == "sqlite",
    reason="needs row locks (Postgres); SQLite fails closed instead",
)


@pytest.mark.django_db(transaction=True)
@requires_row_locks
def test_concurrent_wrong_guesses_cannot_exceed_attempt_cap():
    # Regression (#378): the confirm endpoint used to read, check,
    # and increment the attempt counter without a lock, so parallel
    # guesses each saw attempts=0 and the cap never engaged. With
    # the row lock serialising check-and-increment, exactly
    # SENDER_VERIFICATION_MAX_ATTEMPTS guesses are ever checked:
    # no guess succeeds, the counter stops at the cap, the code is
    # burned, and even the correct code is dead afterwards.
    client = APIClient()
    draft = upload_draft(client).json()
    token = draft["draft_token"]
    assert _request_code(client, draft["id"], token).status_code == 200
    code = _code_from_outbox()
    wrong = "000000" if code != "000000" else "111111"

    results = _run_concurrently(
        lambda c: _confirm(c, draft["id"], token, wrong).status_code, 12
    )

    assert 200 not in results
    assert all(result == 400 for result in results), results
    doc = Document.objects.get(pk=draft["id"])
    assert doc.sender_verification_attempts == 5
    assert doc.sender_verification_code_hash == ""
    assert doc.sender_email_verified_at is None
    assert _confirm(client, draft["id"], token, code).status_code == 400


@pytest.mark.django_db(transaction=True)
@requires_row_locks
def test_concurrent_code_requests_respect_rate_limit():
    # The request limiter counts with an atomic cache increment, so
    # parallel requests cannot each read a stale count and all pass:
    # exactly the hourly cap is issued, the rest answer 429.
    client = APIClient()
    draft = upload_draft(client).json()
    token = draft["draft_token"]
    mail.outbox.clear()

    results = _run_concurrently(
        lambda c: _request_code(c, draft["id"], token).status_code, 12
    )

    assert sorted(results) == [200] * 5 + [429] * 7, results
    assert len(mail.outbox) == 5


@pytest.mark.django_db
def test_request_and_confirm_lock_document_row():
    # Both endpoints re-read the document under select_for_update
    # inside a transaction (the two-step verification pattern), so
    # check-and-increment and code issuance serialise per document
    # on databases with row locks. SQLite accepts and ignores the
    # clause, so assert the lock is requested rather than its SQL.
    client = APIClient()
    draft = upload_draft(client).json()
    token = draft["draft_token"]
    real_select_for_update = QuerySet.select_for_update
    with mock.patch.object(
        QuerySet, "select_for_update", autospec=True,
        side_effect=lambda qs, *a, **kw: real_select_for_update(qs, *a, **kw),
    ) as spy:
        assert _request_code(client, draft["id"], token).status_code == 200
        request_locks = spy.call_count
        code = _code_from_outbox()
        wrong = "000000" if code != "000000" else "111111"
        assert _confirm(client, draft["id"], token, wrong).status_code == 400
    assert request_locks >= 1
    assert spy.call_count > request_locks


def test_request_limiter_consumes_atomically():
    # The limiter itself needs no database: parallel consumes take
    # exactly the cap, and a rejected consume releases every slot
    # it took, so the stored counts never exceed the cap.
    from apps.signing.views import _consume_sender_verification_request

    keys = [
        "sender-verify-request:doc:test",
        "sender-verify-request:email:test@example.com",
    ]
    results = _run_concurrently(
        lambda c: 200
        if _consume_sender_verification_request(keys, 5, 3600)
        else 429,
        12,
    )
    assert sorted(results) == [200] * 5 + [429] * 7, results
    assert [cache.get(key) for key in keys] == [5, 5]
    assert not _consume_sender_verification_request(keys, 5, 3600)
    assert [cache.get(key) for key in keys] == [5, 5]
