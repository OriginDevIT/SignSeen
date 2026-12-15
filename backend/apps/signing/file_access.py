"""Authorized file access for stored document files (#308).

Stored files (original and sealed PDFs, witness photos, signature
images) are never served from a public media path. They are served
by Django endpoints after an authorization check, and API payloads
carry short-lived signed download links only to callers who already
hold a credential for the document: the authenticated owner, the
draft-token holder (the anonymous sender), a signer session token
for the document, or a verified-email account that signed the
document (the signed-documents archive).

A signed download token is scoped to one file of one document (and,
for evidence images, one session) and expires after
DOWNLOAD_TOKEN_MAX_AGE_SECONDS. It is issued only inside payloads to
the callers above, so a plain browser download link works without
headers while the link itself stays unguessable and short-lived.
"""

import os
import shutil

from django.conf import settings
from django.core import signing

DOWNLOAD_TOKEN_SALT = "signseen.document-file-download"
DOWNLOAD_TOKEN_MAX_AGE_SECONDS = 60 * 60

# File kinds a signed download token can be scoped to.
ORIGINAL = "original"
SIGNED = "signed"
PHOTO = "photo"
SIGNATURE = "signature"
DOCUMENT_FILE_KINDS = (ORIGINAL, SIGNED)
EVIDENCE_KINDS = (PHOTO, SIGNATURE)


def delete_session_evidence_files(session_ids) -> None:
    """Remove stored evidence images (witness photo, signature) for
    the given sessions. Called when the owning document is deleted,
    purged, or removed with its owner's account, so the witness
    photo's retention stays tied to the signing record instead of
    outliving it as an orphaned file. Missing directories are fine.
    """
    for session_id in session_ids:
        path = os.path.join(settings.MEDIA_ROOT, "sessions", str(session_id))
        shutil.rmtree(path, ignore_errors=True)


def make_download_token(document_id, kind, session_id=None) -> str:
    payload = {"doc": str(document_id), "kind": kind}
    if session_id is not None:
        payload["session"] = str(session_id)
    return signing.dumps(payload, salt=DOWNLOAD_TOKEN_SALT)


def download_token_valid(token, document_id, kind, session_id=None) -> bool:
    """True when `token` is an unexpired signed token scoped to
    exactly this document, file kind, and (for evidence) session."""
    if not token:
        return False
    try:
        payload = signing.loads(
            token,
            salt=DOWNLOAD_TOKEN_SALT,
            max_age=DOWNLOAD_TOKEN_MAX_AGE_SECONDS,
        )
    except signing.BadSignature:
        return False
    if not isinstance(payload, dict):
        return False
    if payload.get("doc") != str(document_id):
        return False
    if payload.get("kind") != kind:
        return False
    expected_session = str(session_id) if session_id is not None else None
    return payload.get("session") == expected_session


def document_file_url(document_id, kind) -> str:
    """Signed download path for a document PDF, for payloads to
    callers with file access. Relative: the frontend prepends the
    API base (mediaUrl)."""
    token = make_download_token(document_id, kind)
    return f"/api/documents/{document_id}/files/{kind}/?download_token={token}"


def evidence_file_url(document_id, session_id, kind) -> str:
    """Signed download path for one session's evidence image."""
    token = make_download_token(document_id, kind, session_id)
    return (
        f"/api/documents/{document_id}/sessions/{session_id}"
        f"/evidence/{kind}/?download_token={token}"
    )


def brand_logo_url(account) -> str | None:
    """Public brand-logo path for an account, or None without a
    logo. Logos are shown to signers in the ceremony, so the logo
    endpoint is public by design; the account UUID in the path is
    the only identifier exposed."""
    if account is None or not account.brand_logo:
        return None
    return f"/api/auth/branding/{account.id}/logo/"


def user_has_file_access(user, document) -> bool:
    """True when an authenticated account may download the
    document's files: the owner, or a verified-email account whose
    email matches a signed session on the document (the
    signed-documents archive). Signer-email matching is keyed by
    address alone, so it requires proof of control of that address
    (#351) - an unverified account registered with someone else's
    address gets no access to documents they signed. Owner access
    does not depend on verification."""
    if user is None or not getattr(user, "is_authenticated", False):
        return False
    if document.owner_id is not None and document.owner_id == user.pk:
        return True
    if not getattr(user, "email_verified", False):
        return False
    email = (getattr(user, "email", "") or "").strip()
    if not email:
        return False
    # Import here: models import nothing from this module, but the
    # serializer imports both, and a top-level import would cycle
    # through the app registry at import time in some entry points.
    from .models import SigningSession

    return document.sessions.filter(
        signer_email__iexact=email,
        status=SigningSession.Status.SIGNED,
    ).exists()
