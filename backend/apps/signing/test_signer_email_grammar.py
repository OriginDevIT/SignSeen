"""Signer invite and reminder openings are grammatical with and
without a signer name (#469)."""

import io
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from django.core import mail
from django.test import override_settings

from apps.signing.notifications import send_signer_invite, send_signing_reminder


class _OriginalFile:
    def open(self, mode):
        return io.BytesIO(b"%PDF-1.4 test")


def _document():
    return SimpleNamespace(
        id=1,
        title="Contract",
        signing_mode="parallel",
        signing_deadline=datetime(2027, 1, 31, tzinfo=timezone.utc),
        original_file=_OriginalFile(),
        original_filename="contract.pdf",
    )


def _session(name):
    return SimpleNamespace(
        signer_name=name,
        signer_email="signer@example.com",
        token="test-token",
    )


@pytest.mark.parametrize(
    "name,expected",
    [
        ("Jane Doe", 'Jane Doe, you are asked to sign "Contract".'),
        ("", 'You are asked to sign "Contract".'),
    ],
)
@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
def test_invite_opening(name, expected):
    send_signer_invite(_document(), _session(name))
    assert len(mail.outbox) == 1
    assert mail.outbox[0].body.startswith(expected)


@pytest.mark.parametrize(
    "name,expected",
    [
        ("Jane Doe", 'Jane Doe, you are asked to sign "Contract" by 2027-01-31.'),
        ("", 'You are asked to sign "Contract" by 2027-01-31.'),
    ],
)
@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
def test_reminder_opening(name, expected):
    assert send_signing_reminder(_document(), _session(name), "7d") is True
    assert len(mail.outbox) == 1
    assert mail.outbox[0].body.startswith(expected)
