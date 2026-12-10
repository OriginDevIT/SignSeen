"""Public document verification (issue #74).

Anyone can upload a PDF that is supposedly signed by this system and
get a verdict: valid or invalid. Anything not valid is invalid,
including PDFs not created by SignSeen.

The verdict is decided against the stored audit trail, never against
what the file claims about itself: the certificate page is only used
to find the document / session / seal the file *claims*, and every
claim is then checked against the trail.

No storage: the upload is read into memory, checked, and the uploaded
file object is closed (which deletes the temp file Django wrote for
larger uploads) before the view returns. The file is never written to
the media volume, never logged, and no database record of the
verification is kept.
"""

import hashlib
import re

import pymupdf
from django.conf import settings
from django.core.cache import cache
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    parser_classes,
    permission_classes,
)
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from .hashing import verify_chain
from .models import AuditEvent, Document, SigningSession
from .views import _utc_timestamp

MAX_VERIFY_BYTES = 15 * 1024 * 1024  # 15 MB upload cap
PDF_MAGIC = b"%PDF-"

# Verdicts for an invalid upload. The category is the whole answer:
# no internal detail (event contents, chain state, which lookup
# failed) is ever exposed.
REASON_NOT_SIGNSEEN = "not_a_signseen_document"
REASON_SEAL_MISMATCH = "seal_mismatch"
REASON_CHAIN_BROKEN = "chain_broken"
REASON_FILE_ALTERED = "file_altered"

# Abuse guards: 1 verification per minute, 20 per hour, per client IP.
# Fixed windows in the cache (the default local-memory cache: per
# process, which is the whole API on the current single-process
# deployment - a shared cache would be needed if the API ever ran
# multi-process).
RATE_LIMIT_MINUTE = 1
RATE_LIMIT_HOUR = 20

_UUID_RE = (
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)
_SEAL_RE = r"[0-9a-fA-F]{64}"

# Certificate pages are appended at seal time, after the original
# pages: at most one page per four signers, plus one more when the
# "Verify" footer spills onto its own page. Extraction never needs
# to read more than this many pages, however long the document is.
MAX_CERTIFICATE_PAGES = 6


_MAX_IP_LEN = 45  # longest possible textual IP address (IPv6)


def _client_ip(request) -> str:
    """Client IP for rate limiting.

    Never trust X-Forwarded-For: proxies append the peer IP, so the
    first entry is whatever the client claimed, and a spoofed value
    buys a fresh rate-limit bucket. Cloudflare overwrites
    CF-Connecting-IP with the real client IP, so prefer it; direct
    connections fall back to the peer IP (REMOTE_ADDR). The value is
    capped at the longest possible textual IP so a forged header
    cannot make an unbounded cache key.
    """
    connecting = request.META.get("HTTP_CF_CONNECTING_IP", "").strip()
    if connecting:
        return connecting[:_MAX_IP_LEN]
    return request.META.get("REMOTE_ADDR", "")[:_MAX_IP_LEN]


def _rate_limited(ip: str) -> str | None:
    """The verification window this IP has used up, or None.

    Returns "minute" or "hour" naming the window that tripped, so the
    429 message can say which limit was hit. Each attempt that reaches
    the checks consumes one slot in both windows; malformed uploads
    (missing / oversized / non-PDF) are rejected before this runs and
    consume nothing. Disabled entirely when VERIFY_RATE_LIMIT_ENABLED
    is off (the Playwright suite only).
    """
    if not getattr(settings, "VERIFY_RATE_LIMIT_ENABLED", True):
        return None
    for key, limit, timeout, window in (
        (f"verify:rl:{ip}:minute", RATE_LIMIT_MINUTE, 60, "minute"),
        (f"verify:rl:{ip}:hour", RATE_LIMIT_HOUR, 3600, "hour"),
    ):
        try:
            count = cache.incr(key)
        except ValueError:
            # First attempt in this window.
            cache.set(key, 1, timeout=timeout)
            count = 1
        if count > limit:
            return window
    return None


def _extract_certificate(
    pdf_bytes: bytes, original_page_count: int | None = None
) -> list[dict] | None:
    """Pull the certificate sections out of a sealed PDF.

    Only the certificate pages are read: the pages after
    `original_page_count` when the seal recorded it (certificate
    pages are always appended last), otherwise the last
    MAX_CERTIFICATE_PAGES pages - a seal from before the count was
    recorded still has its certificate pages last, so the same bound
    applies. A sealed file has at most that many certificate pages
    (one per four signers, plus a footer spill), so extraction work
    is bounded no matter how long the document is: the
    whole-document scan this replaced took 10 seconds on a
    20,000-page PDF (#222).

    Returns a list of {document_id, session_id, audit_seal, page}
    dicts - one per signer section, `page` the 0-based page the
    section was found on - or None when the scanned pages hold no
    SignSeen certificate page or no complete section. A section is
    complete only when it carries all three values; the header check
    keeps a random PDF that happens to contain matching labels from
    getting further (the trail is still the authority either way).
    The page index is what the hash-only endpoint (#267) uses to
    scope sections exactly as this function does when it is called
    with the recorded page count.
    """
    try:
        pdf = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        try:
            total = pdf.page_count
            if (
                isinstance(original_page_count, int)
                and original_page_count >= 0
            ):
                start = original_page_count
            else:
                start = max(0, total - MAX_CERTIFICATE_PAGES)
            end = min(total, start + MAX_CERTIFICATE_PAGES)
            if start >= total:
                return None
            pages_text = [
                (i, pdf[i].get_text()) for i in range(start, end)
            ]
        finally:
            pdf.close()
    except Exception:
        # Unparseable as a PDF (or unreadable pages): not a genuine
        # sealed document, whatever the magic bytes claimed.
        return None
    if not any("SIGNATURE CERTIFICATE" in text for _, text in pages_text):
        return None

    sections: list[dict] = []
    # A section is tracked across page boundaries exactly as the
    # joined-text scan did before: a cell never splits across pages
    # in practice, but the parse must not change with the refactor.
    # The section keeps the page its "Signer:" line was found on.
    current: dict | None = None
    for page_index, text in pages_text:
        for line in text.splitlines():
            line = line.strip()
            if line.startswith("Signer:"):
                current = {"page": page_index}
                sections.append(current)
            elif current is not None:
                match = re.match(rf"Document ID:\s*({_UUID_RE})\s*$", line)
                if match:
                    current["document_id"] = match.group(1).lower()
                    continue
                match = re.match(rf"Session ID:\s*({_UUID_RE})\s*$", line)
                if match:
                    current["session_id"] = match.group(1).lower()
                    continue
                match = re.match(rf"Audit seal:\s*({_SEAL_RE})\s*$", line)
                if match:
                    current["audit_seal"] = match.group(1).lower()
    complete = [
        s
        for s in sections
        if {"document_id", "session_id", "audit_seal"} <= s.keys()
    ]
    return complete or None


def _error(message: str, code=status.HTTP_400_BAD_REQUEST) -> Response:
    return Response({"error": message}, status=code)


@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
@parser_classes([MultiPartParser])
def verify_document(request):
    """Verify an uploaded PDF against the audit trail (public, no auth).

    Checks, in order: (a) parseable PDF with a SignSeen certificate
    page; (b) the claimed document / sessions exist in the trail;
    (c) the claimed seal equals the stored document.sealed event
    hash; (d) every session's audit chain recomputes clean; (e) the
    uploaded bytes' SHA-256 equals the sealed_file.recorded hash -
    i.e. the file is byte-identical to the sealed file.
    """
    uploaded = request.FILES.get("file")
    if uploaded is None:
        return _error("a PDF file is required")
    if uploaded.size > MAX_VERIFY_BYTES:
        return _error("file exceeds the 15 MB limit")
    # The magic bytes are the "is this a PDF" test - before any
    # parsing, and without trusting the client-sent content type.
    try:
        head = uploaded.read(5)
        uploaded.seek(0)
    except Exception:
        return _error("file must be a PDF")
    if head != PDF_MAGIC:
        return _error("file must be a PDF")

    limited_window = _rate_limited(_client_ip(request))
    if limited_window == "minute":
        return _error(
            "You can only validate one document per minute.",
            code=status.HTTP_429_TOO_MANY_REQUESTS,
        )
    if limited_window == "hour":
        return _error(
            "You can only validate 20 documents per hour - try again later.",
            code=status.HTTP_429_TOO_MANY_REQUESTS,
        )

    try:
        pdf_bytes = uploaded.read()
    finally:
        # Deletes the temp file Django wrote for larger uploads;
        # in-memory uploads are unaffected. The bytes live only in
        # this request from here on.
        uploaded.close()

    return Response(_verify_pdf_bytes(pdf_bytes))


def _verify_claims(
    document_id: str, sections: list[dict], file_sha256: str
) -> dict:
    """Run the trail checks for extracted certificate sections.

    Shared by the upload endpoint and the hash-only endpoint (#267):
    the checks never look at where the sections came from, only at
    the sections, the file hash, and the audit trail. Checks, in
    order: (b) the claimed document exists in the trail; the claimed
    seal equals the stored document.sealed hash; (a2) scoping to the
    pages after the recorded original page count, when one was
    recorded - a file sealed twice is read as the second seal only;
    (b2) the claimed sessions exist in the trail; (c) the scoped
    seal equals the stored document.sealed hash; (d) every audit
    chain for the document recomputes clean; (e) the file hash
    equals the sealed_file.recorded hash - i.e. the file is
    byte-identical to the sealed file. `sections` must be in page
    order; the claim is the last section, the most recent
    certificate in the file.
    """
    # (b) The claimed document exists in the trail.
    doc = Document.objects.filter(pk=document_id).first()
    if doc is None:
        return {"valid": False, "reason": REASON_NOT_SIGNSEEN}

    # The claimed seal equals the stored document.sealed hash; the
    # sealed event is also the anchor for the recorded file below.
    sealed = (
        AuditEvent.objects.filter(
            session__document=doc, event_type="document.sealed"
        )
        .order_by("created_at")
        .first()
    )
    if sealed is None or sections[-1]["audit_seal"] != sealed.hash:
        return {"valid": False, "reason": REASON_SEAL_MISMATCH}

    # (a2) Scoped re-extraction (#222). The seal records how many
    # pages the original had, and the certificate pages sit right
    # after them - so a file sealed twice (an already-sealed PDF
    # sealed again) is read as the second seal only, never as the
    # two document IDs the whole file carries. When no count was
    # recorded (a seal from before this was stored), the sections
    # stand as extracted: they already come from only the last
    # certificate pages. The upload path re-extracts from the
    # recorded offset; the hash endpoint filters the client-supplied
    # sections by the page each was found on - the same cut.
    recorded = (
        AuditEvent.objects.filter(
            session=sealed.session, event_type="sealed_file.recorded"
        )
        .order_by("created_at")
        .first()
    )
    page_count = recorded.payload.get("original_page_count") if recorded else None
    if isinstance(page_count, int) and page_count >= 0:
        scoped = [s for s in sections if s["page"] >= page_count]
        if not scoped:
            # The trail says the certificate pages sit after page N,
            # but nothing there parses as a certificate: pages were
            # inserted or removed before them after sealing.
            return {"valid": False, "reason": REASON_FILE_ALTERED}
        scoped_ids = {s["document_id"] for s in scoped}
        scoped_seals = {s["audit_seal"] for s in scoped}
        if scoped_ids != {document_id}:
            # The certificate at the recorded offset names a
            # different document than the identification pass found.
            return {"valid": False, "reason": REASON_FILE_ALTERED}
        if len(scoped_seals) != 1:
            return {"valid": False, "reason": REASON_SEAL_MISMATCH}
        sections = scoped

    # (b2) The claimed sessions exist in the trail.
    sessions = {}
    for section in sections:
        session = SigningSession.objects.filter(
            pk=section["session_id"], document_id=doc.id
        ).first()
        if session is None:
            return {"valid": False, "reason": REASON_NOT_SIGNSEEN}
        sessions[section["session_id"]] = session

    # (c) The scoped seal equals the stored document.sealed hash.
    if sections[0]["audit_seal"] != sealed.hash:
        return {"valid": False, "reason": REASON_SEAL_MISMATCH}

    # (d) Every audit chain for the document recomputes clean (#225).
    # Only the sealing session's chain was checked before, so a
    # tampered earlier signer's chain passed verification.
    for session in doc.sessions.all():
        if not verify_chain(session):
            return {"valid": False, "reason": REASON_CHAIN_BROKEN}

    # (e) The bytes are byte-identical to the sealed file.
    if recorded is None or recorded.payload.get("signed_sha256") != file_sha256:
        # The trail carries no sealed-file hash (a seal recorded
        # before that event existed), or the bytes differ: either way
        # byte-identity cannot be established, so fail closed.
        return {"valid": False, "reason": REASON_FILE_ALTERED}

    return {
        "valid": True,
        "document_title": doc.title,
        "signed_at": _utc_timestamp(sealed.created_at),
        "signer_count": len(sections),
    }


def _verify_pdf_bytes(pdf_bytes: bytes) -> dict:
    """Run the five checks against PDF bytes; return the verdict dict.

    Shared by the upload endpoint and the stored-file endpoint: the
    checks never look at where the bytes came from, only at the
    bytes and the audit trail. Checks, in order: (a) parseable PDF
    with a SignSeen certificate page; (b) the claimed document /
    sessions exist in the trail; (c) the claimed seal equals the
    stored document.sealed event hash; (d) the audit chain
    recomputes clean; (e) the bytes' SHA-256 equals the
    sealed_file.recorded hash - i.e. the file is byte-identical to
    the sealed file. The trail checks live in _verify_claims, which
    the hash-only endpoint (#267) calls with client-extracted
    sections, so both paths agree by construction.
    """
    file_sha256 = hashlib.sha256(pdf_bytes).hexdigest()

    # (a) Parseable PDF with a SignSeen certificate page. This first
    # pass only identifies the claimed document: the most recent
    # certificate in the file is the one appended last, so the last
    # section names the claim - a file sealed twice carries two
    # certificates, and only the second one is this file's seal
    # (#222).
    sections = _extract_certificate(pdf_bytes)
    if not sections:
        return {"valid": False, "reason": REASON_NOT_SIGNSEEN}
    document_id = sections[-1]["document_id"]

    return _verify_claims(document_id, sections, file_sha256)


# Hash-only verification (#267): the client-side path. The browser
# parses the PDF, extracts the certificate claims, and hashes the
# file locally - the document bytes never leave the device. This
# endpoint receives only identifiers and hashes, and runs exactly
# the same trail checks _verify_pdf_bytes runs. A hash is all the
# server ever needed from the bytes: SHA-256 preimage resistance
# means the recorded file hash identifies the sealed file as
# strongly as the bytes themselves.
_MAX_HASH_SECTIONS = 64
_HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_UUID_RE_COMPILED = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)


def _parse_hash_claim(data) -> tuple[dict | None, str | None]:
    """Validate a hash-only claim body.

    Returns (claim, None) on success - claim is
    {sections, file_sha256, total_pages} with sections in page
    order - or (None, error message) when the shape is wrong. Only
    the shape is validated here: a well-shaped claim that names no
    real document is a verdict (not_a_signseen_document), never a
    400. Signer names and emails are never part of a claim: the
    server needs only IDs, seals, and hashes, so the client must
    not send anything else.
    """
    if not isinstance(data, dict):
        return None, "a JSON object is required"
    sections = data.get("sections")
    file_sha256 = data.get("file_sha256")
    total_pages = data.get("total_pages")
    if not isinstance(sections, list) or not sections:
        return None, "sections must be a non-empty list"
    if len(sections) > _MAX_HASH_SECTIONS:
        return None, "too many certificate sections"
    if not isinstance(file_sha256, str) or not _HEX64_RE.match(file_sha256):
        return None, "file_sha256 must be a 64-character hex digest"
    if not isinstance(total_pages, int) or isinstance(total_pages, bool):
        return None, "total_pages must be an integer"
    if total_pages <= 0:
        return None, "total_pages must be positive"
    parsed = []
    for section in sections:
        if not isinstance(section, dict):
            return None, "each section must be an object"
        document_id = section.get("document_id")
        session_id = section.get("session_id")
        audit_seal = section.get("audit_seal")
        page = section.get("page")
        if (
            not isinstance(document_id, str)
            or not _UUID_RE_COMPILED.match(document_id)
        ):
            return None, "each section needs a document_id UUID"
        if (
            not isinstance(session_id, str)
            or not _UUID_RE_COMPILED.match(session_id)
        ):
            return None, "each section needs a session_id UUID"
        if not isinstance(audit_seal, str) or not _HEX64_RE.match(audit_seal):
            return None, "each section needs a 64-character hex audit seal"
        if (
            not isinstance(page, int)
            or isinstance(page, bool)
            or page < 0
            or page >= total_pages
        ):
            return None, "each section needs a page inside the document"
        parsed.append(
            {
                "document_id": document_id.lower(),
                "session_id": session_id.lower(),
                "audit_seal": audit_seal.lower(),
                "page": page,
            }
        )
    parsed.sort(key=lambda s: s["page"])
    return (
        {
            "sections": parsed,
            "file_sha256": file_sha256.lower(),
            "total_pages": total_pages,
        },
        None,
    )


@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def verify_document_hash(request):
    """Verify a document from a hash-only claim (public, no auth).

    The client-side verification path (#267): the browser parsed
    the PDF and hashed it locally, so no document bytes arrive
    here - only the certificate claims (document / session IDs and
    audit seals, with the page each was found on), the file's
    SHA-256, and the page count. The verdict runs the same trail
    checks as the upload endpoint, through _verify_claims, so the
    two paths agree on the same document. The per-IP rate limits
    apply exactly as on the upload endpoint, and malformed claims
    are rejected before the limiter runs, consuming nothing.
    """
    claim, error = _parse_hash_claim(request.data)
    if error is not None:
        return _error(error)

    limited_window = _rate_limited(_client_ip(request))
    if limited_window == "minute":
        return _error(
            "You can only validate one document per minute.",
            code=status.HTTP_429_TOO_MANY_REQUESTS,
        )
    if limited_window == "hour":
        return _error(
            "You can only validate 20 documents per hour - try again later.",
            code=status.HTTP_429_TOO_MANY_REQUESTS,
        )

    sections = claim["sections"]
    document_id = sections[-1]["document_id"]
    return Response(
        _verify_claims(document_id, sections, claim["file_sha256"])
    )


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def verify_stored_document(request, doc_id):
    """Verify the stored sealed file for a document (public, no auth).

    The same five checks as the upload endpoint, run against the
    sealed file already on disk instead of an upload. Only a sealed
    document has anything to check. The document UUID is already
    the public tracking key, so this exposes nothing the tracking
    page does not already show; the per-IP rate limits apply here
    exactly as on the upload endpoint.
    """
    doc = get_object_or_404(Document, pk=doc_id)
    if doc.status != Document.Status.SIGNED or not doc.signed_file:
        return _error("document is not sealed")

    limited_window = _rate_limited(_client_ip(request))
    if limited_window == "minute":
        return _error(
            "You can only validate one document per minute.",
            code=status.HTTP_429_TOO_MANY_REQUESTS,
        )
    if limited_window == "hour":
        # The message names the cap, so it reads it from the
        # constant rather than repeating the number.
        return _error(
            f"You can only validate {RATE_LIMIT_HOUR} documents per hour - try again later.",
            code=status.HTTP_429_TOO_MANY_REQUESTS,
        )

    try:
        pdf_bytes = doc.signed_file.read()
    except OSError:
        # The trail says the document was sealed but the file is
        # gone from disk: fail with a server error, never a verdict.
        return _error(
            "sealed file is unavailable",
            code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )
    return Response(_verify_pdf_bytes(pdf_bytes))
