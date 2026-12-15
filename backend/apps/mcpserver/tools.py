"""MCP tools for SignSeen (#278).

Each tool is a thin wrapper over the versioned public API (#260):
the tool builds a request with the caller's API key and dispatches
it to the same view the HTTP API runs, so authentication, the
per-document signer caps, the draft / pending / storage limits, and
the per-key rate limits apply exactly as on the web. Nothing here
re-implements a limit.

Signing-link privacy holds by construction: the API responses never
carry a session token or signing URL, so no tool result can expose
one - the sender signs through the web dashboard, and signers use
the links emailed to them.
"""

import base64
import binascii
import json
import uuid

from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import FileResponse
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory

from apps.publicapi import views as api_views
from apps.signing.models import Document

_FACTORY = APIRequestFactory()


class McpToolError(Exception):
    """A tool call failed in a way the caller should see: the
    message becomes the tool result's error text (isError)."""


def _auth_headers(api_key: str) -> dict:
    return {"HTTP_AUTHORIZATION": f"Bearer {api_key}"}


def _call(view, request, *args, **kwargs):
    """Dispatch an in-process request to a v1 view and return
    (status, payload) for a JSON response, or raise McpToolError
    with the API's own error message."""
    response = view(request, *args, **kwargs)
    if isinstance(response, FileResponse):
        return response
    if not isinstance(response, Response):
        raise McpToolError("the API returned an unexpected response")
    if response.status_code >= 400:
        data = response.data or {}
        raise McpToolError(
            str(data.get("error") or f"request failed ({response.status_code})")
        )
    return response


def _json(view, request, *args, **kwargs):
    response = _call(view, request, *args, **kwargs)
    if isinstance(response, FileResponse):
        raise McpToolError("the API returned a file where JSON was expected")
    return response.data


def _document_id(arguments: dict) -> str:
    raw = arguments.get("document_id")
    if not isinstance(raw, str) or not raw.strip():
        raise McpToolError("document_id is required")
    try:
        uuid.UUID(raw.strip())
    except ValueError:
        raise McpToolError("document_id must be a UUID")
    return raw.strip()


def _optional_str(arguments: dict, name: str):
    value = arguments.get(name)
    if value is None:
        return None
    if not isinstance(value, str):
        raise McpToolError(f"{name} must be a string")
    return value


def _optional_bool(arguments: dict, name: str):
    value = arguments.get(name)
    if value is None:
        return None
    if not isinstance(value, bool):
        raise McpToolError(f"{name} must be true or false")
    return value


def _optional_int(arguments: dict, name: str):
    value = arguments.get(name)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise McpToolError(f"{name} must be an integer")
    return value


# ---------------------------------------------------------------------------
# Tool handlers: (server, arguments) -> result dict, rendered as JSON text.
# ---------------------------------------------------------------------------


def create_document(server, arguments: dict) -> dict:
    title = arguments.get("title")
    if not isinstance(title, str) or not title.strip():
        raise McpToolError("title is required")
    filename = arguments.get("filename")
    if not isinstance(filename, str) or not filename.strip():
        raise McpToolError("filename is required")
    file_b64 = arguments.get("file_base64")
    if not isinstance(file_b64, str) or not file_b64.strip():
        raise McpToolError("file_base64 is required")
    try:
        pdf_bytes = base64.b64decode(file_b64, validate=True)
    except (binascii.Error, ValueError):
        raise McpToolError("file_base64 must be valid base64")
    signers = arguments.get("signers")
    if not isinstance(signers, list) or not signers:
        raise McpToolError("signers is required: a list of {name, email}")
    data = {
        "title": title.strip(),
        "file": SimpleUploadedFile(
            filename.strip(), pdf_bytes, content_type="application/pdf"
        ),
        "signers": json.dumps(signers),
    }
    mode = _optional_str(arguments, "signing_mode")
    if mode is not None:
        data["signing_mode"] = mode
    sender_email = _optional_str(arguments, "sender_email")
    if sender_email is not None:
        data["sender_email"] = sender_email
    deadline = _optional_str(arguments, "signing_deadline")
    if deadline is not None:
        data["signing_deadline"] = deadline
    photo_required = _optional_bool(arguments, "photo_required")
    if photo_required is not None:
        data["photo_required"] = photo_required
    reminders = _optional_bool(arguments, "reminders_enabled")
    if reminders is not None:
        data["reminders_enabled"] = reminders
    request = _FACTORY.post(
        "/api/v1/documents/", data, format="multipart", **_auth_headers(server.api_key)
    )
    return _json(api_views.documents, request)


def list_documents(server, arguments: dict) -> dict:
    query = {}
    status_filter = _optional_str(arguments, "status")
    if status_filter is not None:
        if status_filter not in Document.Status.values:
            raise McpToolError(
                "status must be one of: " + ", ".join(Document.Status.values)
            )
        query["status"] = status_filter
    page = _optional_int(arguments, "page")
    if page is not None:
        query["page"] = page
    page_size = _optional_int(arguments, "page_size")
    if page_size is not None:
        query["page_size"] = page_size
    request = _FACTORY.get(
        "/api/v1/documents/", query, **_auth_headers(server.api_key)
    )
    return _json(api_views.documents, request)


def get_document(server, arguments: dict) -> dict:
    doc_id = _document_id(arguments)
    request = _FACTORY.get(
        f"/api/v1/documents/{doc_id}/", **_auth_headers(server.api_key)
    )
    return _json(api_views.document_detail, request, doc_id)


def list_signers(server, arguments: dict) -> dict:
    doc_id = _document_id(arguments)
    request = _FACTORY.get(
        f"/api/v1/documents/{doc_id}/signers/", **_auth_headers(server.api_key)
    )
    return {"signers": _json(api_views.list_signers, request, doc_id)}


def send_document(server, arguments: dict) -> dict:
    doc_id = _document_id(arguments)
    # The sender representation (#429) is forwarded as given: the
    # API rejects the send unless it is explicitly true.
    request = _FACTORY.post(
        f"/api/v1/documents/{doc_id}/send/",
        {
            "sender_age_representation": arguments.get(
                "sender_age_representation"
            )
            is True
        },
        format="json",
        **_auth_headers(server.api_key),
    )
    return _json(api_views.send_document, request, doc_id)


def download_sealed_pdf(server, arguments: dict) -> dict:
    """The sealed PDF as a base64 blob. The API answers 409 until
    the document is signed, so there is never a partial file."""
    doc_id = _document_id(arguments)
    request = _FACTORY.get(
        f"/api/v1/documents/{doc_id}/sealed/", **_auth_headers(server.api_key)
    )
    response = _call(api_views.download_sealed, request, doc_id)
    if not isinstance(response, FileResponse):
        raise McpToolError("the sealed PDF is not available yet")
    content = b"".join(response.streaming_content)
    return {
        "filename": f"{doc_id}-signed.pdf",
        "size_bytes": len(content),
        "_blob": {
            "data": base64.b64encode(content).decode(),
            "mimeType": "application/pdf",
            "filename": f"{doc_id}-signed.pdf",
        },
    }


def cancel_document(server, arguments: dict) -> dict:
    doc_id = _document_id(arguments)
    request = _FACTORY.post(
        f"/api/v1/documents/{doc_id}/cancel/",
        {},
        format="json",
        **_auth_headers(server.api_key),
    )
    return _json(api_views.cancel_document, request, doc_id)


# ---------------------------------------------------------------------------
# Tool registry
# ---------------------------------------------------------------------------


def _schema(properties: dict, required: list) -> dict:
    return {
        "type": "object",
        "properties": properties,
        "required": required,
        "additionalProperties": False,
    }


TOOLS = [
    {
        "name": "create_document",
        "description": (
            "Create a SignSeen document as a draft from a PDF, DOC, or "
            "DOCX file. The file is passed base64-encoded. Signers are "
            "a list of {name, email}; the free tier allows at most 2 "
            "signers per document, Premium up to 20. Returns the draft "
            "document. Send it with send_document. Never returns a "
            "signing link: signers get their links by email."
        ),
        "inputSchema": _schema(
            {
                "title": {"type": "string", "description": "Document title."},
                "filename": {
                    "type": "string",
                    "description": "Original filename, e.g. contract.pdf.",
                },
                "file_base64": {
                    "type": "string",
                    "description": "Base64-encoded PDF, DOC, or DOCX file (max 25 MB).",
                },
                "signers": {
                    "type": "array",
                    "description": "Signers as {name, email} objects.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string"},
                            "email": {"type": "string"},
                        },
                        "required": ["email"],
                    },
                },
                "signing_mode": {
                    "type": "string",
                    "enum": ["parallel", "sequential"],
                    "description": "Signing order; sequential is Premium, free is parallel.",
                },
                "sender_email": {
                    "type": "string",
                    "description": "Must match the API key's account email.",
                },
                "signing_deadline": {
                    "type": "string",
                    "description": "ISO date (YYYY-MM-DD) or datetime; within 30 days.",
                },
                "photo_required": {
                    "type": "boolean",
                    "description": "Require a witness photo from each signer (Premium).",
                },
                "reminders_enabled": {
                    "type": "boolean",
                    "description": "Send signing reminders to pending signers.",
                },
            },
            ["title", "filename", "file_base64", "signers"],
        ),
        "handler": create_document,
    },
    {
        "name": "list_documents",
        "description": (
            "List the API key account's documents, newest first, "
            "paginated (50 per page by default, 100 at most). Filter by "
            "status: draft, pending, signed, expired, or cancelled."
        ),
        "inputSchema": _schema(
            {
                "status": {
                    "type": "string",
                    "enum": list(Document.Status.values),
                },
                "page": {"type": "integer", "minimum": 1},
                "page_size": {"type": "integer", "minimum": 1, "maximum": 100},
            },
            [],
        ),
        "handler": list_documents,
    },
    {
        "name": "get_document",
        "description": (
            "Get one document with its status and every signer's "
            "status (pending, signed, declined, expired), including "
            "whether the sealed PDF is available. Never returns a "
            "signing link."
        ),
        "inputSchema": _schema(
            {
                "document_id": {
                    "type": "string",
                    "description": "The document's UUID.",
                },
            },
            ["document_id"],
        ),
        "handler": get_document,
    },
    {
        "name": "list_signers",
        "description": (
            "List a document's signers with their status, order, and "
            "signed_at timestamp. Never returns a signing link."
        ),
        "inputSchema": _schema(
            {
                "document_id": {
                    "type": "string",
                    "description": "The document's UUID.",
                },
            },
            ["document_id"],
        ),
        "handler": list_signers,
    },
    {
        "name": "send_document",
        "description": (
            "Send a draft document for signature. Signers get their "
            "signing links by email; the result carries signer status "
            "only, never the links. Requires "
            "sender_age_representation=true: the sender represents "
            "that each signer is 18 or older."
        ),
        "inputSchema": _schema(
            {
                "document_id": {
                    "type": "string",
                    "description": "The document's UUID.",
                },
                "sender_age_representation": {
                    "type": "boolean",
                    "description": (
                        "Must be true: the sender represents that "
                        "each signer is 18 or older."
                    ),
                },
            },
            ["document_id", "sender_age_representation"],
        ),
        "handler": send_document,
    },
    {
        "name": "download_sealed_pdf",
        "description": (
            "Download the sealed (signed) PDF for a document, as a "
            "base64-encoded PDF blob. Only available once the document "
            "is signed; before that it fails."
        ),
        "inputSchema": _schema(
            {
                "document_id": {
                    "type": "string",
                    "description": "The document's UUID.",
                },
            },
            ["document_id"],
        ),
        "handler": download_sealed_pdf,
    },
    {
        "name": "cancel_document",
        "description": (
            "Cancel (void) a draft or pending document. Pending "
            "signing links stop working. A signed, expired, or "
            "already-cancelled document cannot be cancelled."
        ),
        "inputSchema": _schema(
            {
                "document_id": {
                    "type": "string",
                    "description": "The document's UUID.",
                },
            },
            ["document_id"],
        ),
        "handler": cancel_document,
    },
]


def tool_definitions() -> list:
    """The tools/list payload: name, description, inputSchema."""
    return [
        {
            "name": tool["name"],
            "description": tool["description"],
            "inputSchema": tool["inputSchema"],
        }
        for tool in TOOLS
    ]


def call_tool(server, name: str, arguments: dict) -> dict:
    """Run a tool and render the MCP result object: a text part
    carrying the JSON result (plus a blob part for the sealed PDF),
    or an isError result when the call fails."""
    for tool in TOOLS:
        if tool["name"] != name:
            continue
        try:
            result = tool["handler"](server, arguments)
        except McpToolError as exc:
            return {
                "content": [{"type": "text", "text": f"Error: {exc}"}],
                "isError": True,
            }
        except Exception as exc:  # never leak a traceback to the caller
            return {
                "content": [
                    {
                        "type": "text",
                        "text": f"Error: the tool failed ({type(exc).__name__})",
                    }
                ],
                "isError": True,
            }
        blob = result.pop("_blob", None) if isinstance(result, dict) else None
        content = [
            {"type": "text", "text": json.dumps(result, default=str)}
        ]
        if blob is not None:
            content.append(
                {
                    "type": "blob",
                    "data": blob["data"],
                    "mimeType": blob["mimeType"],
                }
            )
        return {"content": content}
    return {
        "content": [{"type": "text", "text": f"Error: unknown tool: {name}"}],
        "isError": True,
    }
