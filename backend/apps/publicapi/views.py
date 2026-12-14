"""Versioned public API (#260).

Everything here authenticates with an API key scoped to one account
(``Authorization: Bearer ss_...`` or ``X-Api-Key: ss_...``). The
account is the identity: documents are owned by it, the sender email
is the account's email, and the web product's limits (signer caps,
draft / pending caps, storage caps) apply exactly as on the web.
Signing links are never exposed here: no response carries a session
token or signing URL, whatever the caller's relationship to the
document - the sender signs through the web dashboard, and signers
use the links emailed to them.

Foundation for later issues: webhooks (#261), embedded signing
(#262), and MCP (#278) build on these same endpoints and this same
key model - none of that delivery is built here.
"""

import functools
import os

from django.core.files.base import ContentFile
from django.db import transaction
from django.http import FileResponse
from rest_framework import status
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    parser_classes,
)
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from apps.signing.convert import (
    ConversionError,
    convert_office_to_pdf,
    validate_document_bytes,
)
from apps.signing.hashing import record_event
from apps.signing.limits import LimitExceeded, check_can_create_document
from apps.signing.models import Document, SigningSession
from apps.signing.verify import _extract_certificate
from apps.signing.views import (
    MAX_DOCUMENT_BYTES,
    UPLOAD_EXTENSIONS,
    _force_mode_for_tier,
    _parse_reminders_enabled,
    _parse_signer_list,
    _photo_required,
    _signing_mode,
    parse_signing_deadline,
    _affirmed,
    send_draft,
)

from .authentication import ApiKeyAuthentication
from .rate_limit import api_key_rate_limited
from .serializers import ApiDocumentSerializer, ApiSignerSerializer

# List pagination: 50 per page by default, 100 at most.
DEFAULT_PAGE_SIZE = 50
MAX_PAGE_SIZE = 100


def _error(message: str, code=status.HTTP_400_BAD_REQUEST) -> Response:
    return Response({"error": message}, status=code)


def _safe_page(value, default: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return number if number >= 1 else default


def _owned_document(request, doc_id):
    """This account's document, or (None, error response). A document
    owned by another account answers the same 404 as a missing one,
    so document ids never leak across accounts. Anonymous (ownerless)
    documents are never visible through the API - API keys are
    account-scoped."""
    try:
        doc = Document.objects.prefetch_related("sessions").get(
            pk=doc_id, owner=request.user
        )
    except Document.DoesNotExist:
        return None, _error("document not found", 404)
    return doc, None


def _api_view(methods):
    """The shared decorators for every v1 endpoint: API-key auth
    only (no session / DRF token auth - those are web credentials),
    per-key rate limiting, and the auth failure rendered in the
    repo's {"error": ...} shape - a presented-but-invalid key answers
    the generic "invalid API key", a missing key "an API key is
    required". No permission class: the wrapper below is the gate,
    so DRF's default {"detail": ...} 401 never escapes."""

    def wrap(func):
        @functools.wraps(func)
        def require_api_key(request, *args, **kwargs):
            if getattr(request, "auth", None) is None:
                if getattr(request, "_api_key_invalid", False):
                    return _error("invalid API key", 401)
                return _error("an API key is required", 401)
            return func(request, *args, **kwargs)

        return api_view(methods)(
            authentication_classes([ApiKeyAuthentication])(
                api_key_rate_limited(require_api_key)
            )
        )

    return wrap


@_api_view(["GET", "POST"])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def documents(request):
    if request.method == "GET":
        return _list_documents(request)
    return _create_document(request)


def _list_documents(request):
    docs = (
        Document.objects.filter(owner=request.user)
        .prefetch_related("sessions")
        .order_by("-created_at")
    )
    status_filter = (request.query_params.get("status") or "").strip()
    if status_filter:
        if status_filter not in Document.Status.values:
            return _error(
                "status must be one of: " + ", ".join(Document.Status.values)
            )
        docs = docs.filter(status=status_filter)
    total = docs.count()
    page = _safe_page(request.query_params.get("page"), 1)
    page_size = min(
        max(_safe_page(request.query_params.get("page_size"), DEFAULT_PAGE_SIZE), 1),
        MAX_PAGE_SIZE,
    )
    start = (page - 1) * page_size
    page_docs = docs[start : start + page_size]
    return Response(
        {
            "documents": ApiDocumentSerializer(page_docs, many=True).data,
            "page": page,
            "page_size": page_size,
            "total": total,
        }
    )


def _create_document(request):
    """Create a document from an upload, as a draft - the same intake
    as the web upload (apps.signing.views.create_document), minus the
    anonymous path and the draft token: the API key is the credential
    here, and the document is owned by the key's account. The sender
    email is the account's email; a different sender_email is
    rejected, so a key can never send as someone else. Send it with
    POST .../send/ once the signers are set."""
    account = request.user
    title = (request.data.get("title") or "").strip()
    if not title:
        return _error("title is required")
    sender_email = (request.data.get("sender_email") or "").strip() or account.email
    if sender_email.lower() != account.email.lower():
        return _error("sender_email must match the API key's account email")
    signing_mode = _signing_mode(request.data)
    if signing_mode is None:
        return _error("signing_mode must be 'sequential' or 'parallel'")
    upload = request.data.get("file")
    if upload is None:
        return _error("file is required")
    if upload.size > MAX_DOCUMENT_BYTES:
        return _error("file exceeds the 25 MB limit")

    original_filename = upload.name or ""
    ext = os.path.splitext(original_filename)[1].lower()
    if ext not in UPLOAD_EXTENSIONS:
        return _error("file must be a PDF, DOC, or DOCX")

    try:
        # Magic-byte check before anything parses the upload: the
        # extension alone proves nothing (#316).
        data = upload.read()
        validate_document_bytes(data, ext)
        if ext == ".pdf":
            pdf_bytes = data
        else:
            pdf_bytes = convert_office_to_pdf(data, original_filename)
    except ConversionError as exc:
        return _error(str(exc))

    # An already-sealed file can never seal verifiably again (#222):
    # reject it at upload, like the web flow.
    if _extract_certificate(pdf_bytes) is not None:
        return _error(
            "file already contains a SignSeen signature certificate - "
            "upload the original unsigned document instead"
        )

    signers, err = _parse_signer_list(request.data, sender_email, account)
    if err is not None:
        return err
    signing_mode = _force_mode_for_tier(signing_mode, account)
    deadline, err = parse_signing_deadline(request.data)
    if err is not None:
        return err
    reminders_enabled = _parse_reminders_enabled(request.data)
    try:
        check_can_create_document(account, sender_email, len(pdf_bytes))
    except LimitExceeded as exc:
        return _error(str(exc), 409)

    doc = Document.objects.create(
        title=title,
        sender_email=sender_email,
        owner=account,
        original_filename=original_filename,
        source=Document.Source.UPLOAD,
        signing_mode=signing_mode,
        photo_required=_photo_required(request.data, account),
        signing_deadline=deadline,
        reminders_enabled=(
            True if reminders_enabled is None else reminders_enabled
        ),
        status=Document.Status.DRAFT,
        signer_list=signers,
    )
    doc.original_file.save(f"document-{doc.id}.pdf", ContentFile(pdf_bytes))
    return Response(
        ApiDocumentSerializer(doc).data, status=status.HTTP_201_CREATED
    )


@_api_view(["GET"])
def document_detail(request, doc_id):
    doc, err = _owned_document(request, doc_id)
    if err is not None:
        return err
    return Response(ApiDocumentSerializer(doc).data)


@_api_view(["POST"])
@parser_classes([JSONParser, FormParser, MultiPartParser])
def send_document(request, doc_id):
    """Send a draft: the shared send core (sessions, field linking,
    invites, pending limit) runs exactly as on the web. Signers get
    their signing links by email; the response carries signer status,
    never the links themselves. The request must carry
    ``sender_age_representation: true`` - the sender represents that
    each signer is 18 or older (#429)."""
    doc, err = _owned_document(request, doc_id)
    if err is not None:
        return err
    sessions, err = send_draft(
        doc,
        request.user,
        sender_age_representation=_affirmed(
            request.data, "sender_age_representation"
        ),
    )
    if err is not None:
        return err
    return Response(
        {
            "document": ApiDocumentSerializer(doc).data,
            "signers": ApiSignerSerializer(sessions, many=True).data,
        },
        status=status.HTTP_201_CREATED,
    )


@_api_view(["GET"])
def list_signers(request, doc_id):
    doc, err = _owned_document(request, doc_id)
    if err is not None:
        return err
    return Response(
        ApiSignerSerializer(doc.sessions.all(), many=True).data
    )


@_api_view(["GET"])
def download_sealed(request, doc_id):
    """The sealed PDF, once the document is signed. Before the seal
    there is no final file: a draft, pending, expired, or cancelled
    document answers 409, never a partial file."""
    doc, err = _owned_document(request, doc_id)
    if err is not None:
        return err
    if doc.status != Document.Status.SIGNED or not doc.signed_file:
        return _error(
            "the sealed PDF is not available yet - the document is not signed",
            409,
        )
    return FileResponse(
        open(doc.signed_file.path, "rb"),
        content_type="application/pdf",
        filename=f"{doc.title} (signed).pdf",
        as_attachment=True,
    )


@_api_view(["POST"])
def cancel_document(request, doc_id):
    """Cancel (void) a draft or pending document. Pending sessions
    are expired with it, so no signing link survives the cancel, and
    each voided session records a document.cancelled audit event.
    Signed sessions stay signed as history. A signed, expired, or
    already-cancelled document cannot be cancelled."""
    doc, err = _owned_document(request, doc_id)
    if err is not None:
        return err
    if doc.status not in (Document.Status.DRAFT, Document.Status.PENDING):
        return _error("only a draft or pending document can be cancelled", 409)
    with transaction.atomic():
        pending = doc.sessions.filter(status=SigningSession.Status.PENDING)
        for session in pending:
            record_event(
                session,
                "document.cancelled",
                {"document_id": str(doc.id)},
            )
        pending.update(status=SigningSession.Status.EXPIRED)
        doc.status = Document.Status.CANCELLED
        doc.save(update_fields=["status", "updated_at"])
    return Response(ApiDocumentSerializer(doc).data)
