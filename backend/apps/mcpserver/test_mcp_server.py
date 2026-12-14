"""Tests for the MCP server (#278).

Covers the JSON-RPC handshake, the tool list, every tool call
through the same public API the HTTP clients use, authentication
failure at startup, the free-tier signer cap, and the signing-link
privacy rule: no tool result ever carries a session token or a
signing URL.
"""

import base64
import io
import json

import pymupdf
import pytest
from django.core.management import CommandError, call_command
from rest_framework.test import APIClient

from apps.accounts.models import Account, ApiKey
from apps.mcpserver.server import McpServer
from apps.mcpserver.tools import tool_definitions
from apps.signing.models import SigningSession

TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)
SIG_DATA_URL = "data:image/png;base64," + base64.b64encode(TINY_PNG).decode()
# Pre-signing affirmations (#429) every sign submit must carry.
SIGNER_AFFIRMATIONS = {
    "terms_privacy_assent": True,
    "electronic_signing_consent": True,
    "age_18_confirmation": True,
}


def make_pdf_bytes(text="Test document") -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    return doc.tobytes()


def _make_account(email="owner@example.com", tier=Account.Tier.FREE):
    account = Account.objects.create_user(email=email, password="longpassword1", email_verified=True)
    if tier != Account.Tier.FREE:
        account.tier = tier
        account.save(update_fields=["tier"])
    return account


def _make_server(email="owner@example.com"):
    account = _make_account(email)
    _, raw_key = ApiKey.generate(account, "mcp key")
    return McpServer(raw_key), raw_key


def _call(server, name, arguments):
    response = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }
    )
    assert "result" in response, response
    return response["result"]


def _call_text(server, name, arguments):
    """The tool result's text part, parsed as JSON."""
    result = _call(server, name, arguments)
    assert result.get("isError") is not True, result
    assert result["content"][0]["type"] == "text"
    return json.loads(result["content"][0]["text"])


def _create_doc(server, signers=None, title="Contract"):
    if signers is None:
        signers = [{"name": "Jane", "email": "jane@example.com"}]
    return _call_text(
        server,
        "create_document",
        {
            "title": title,
            "filename": "contract.pdf",
            "file_base64": base64.b64encode(make_pdf_bytes()).decode(),
            "signers": signers,
        },
    )


def _sign_session(token):
    return APIClient().post(
        f"/api/sessions/{token}/sign/",
        {"signature": SIG_DATA_URL, "device_info": {}, **SIGNER_AFFIRMATIONS},
        format="json",
    )


# ---------------------------------------------------------------------------
# Handshake + tool list
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_initialize_echoes_the_protocol_version():
    server, _ = _make_server()
    response = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "test", "version": "0"},
            },
        }
    )
    assert response["result"]["protocolVersion"] == "2025-03-26"
    assert response["result"]["serverInfo"]["name"] == "signseen"
    assert response["result"]["capabilities"] == {"tools": {}}


@pytest.mark.django_db
def test_initialize_falls_back_to_latest_for_unknown_version():
    server, _ = _make_server()
    response = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "1999-01-01"},
        }
    )
    assert response["result"]["protocolVersion"] == "2025-06-18"


@pytest.mark.django_db
def test_ping_and_notifications():
    server, _ = _make_server()
    assert server.handle_message(
        {"jsonrpc": "2.0", "id": 7, "method": "ping"}
    ) == {"jsonrpc": "2.0", "id": 7, "result": {}}
    # A notification gets no reply.
    assert (
        server.handle_message(
            {"jsonrpc": "2.0", "method": "notifications/initialized"}
        )
        is None
    )


@pytest.mark.django_db
def test_unknown_method_is_32601_and_bad_request_is_32600():
    server, _ = _make_server()
    response = server.handle_message(
        {"jsonrpc": "2.0", "id": 1, "method": "resources/list"}
    )
    assert response["error"]["code"] == -32601
    response = server.handle_message({"jsonrpc": "2.0", "id": 1})
    assert response["error"]["code"] == -32600


@pytest.mark.django_db
def test_tools_list_covers_the_required_tools():
    names = {tool["name"] for tool in tool_definitions()}
    assert {
        "create_document",
        "list_documents",
        "get_document",
        "download_sealed_pdf",
    } <= names
    for tool in tool_definitions():
        assert tool["inputSchema"]["type"] == "object"
        assert tool["description"]


@pytest.mark.django_db
def test_unknown_tool_is_an_is_error_result():
    server, _ = _make_server()
    result = _call(server, "no_such_tool", {})
    assert result["isError"] is True
    assert "unknown tool" in result["content"][0]["text"]


# ---------------------------------------------------------------------------
# Tool calls
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_create_and_list_documents():
    server, _ = _make_server()
    doc = _create_doc(server)
    assert doc["status"] == "draft"
    assert doc["title"] == "Contract"
    assert "signer_list" not in doc
    assert doc["signers"][0]["signer_name"] == "Jane"
    assert doc["signers"][0]["signer_email"] == "jane@example.com"
    assert doc["signers"][0]["status"] == "draft"
    # No credential ever leaks in a tool result.
    assert "draft_token" not in doc
    assert "signing_url" not in doc
    listed = _call_text(server, "list_documents", {})
    assert listed["total"] == 1
    assert listed["documents"][0]["id"] == doc["id"]


@pytest.mark.django_db
def test_list_documents_is_scoped_to_the_key_account():
    first, _ = _make_server("first@example.com")
    second, _ = _make_server("second@example.com")
    _create_doc(first, title="First doc")
    listed = _call_text(second, "list_documents", {})
    assert listed["total"] == 0
    # And the other account's document is not reachable by id.
    doc_id = _call_text(first, "list_documents", {})["documents"][0]["id"]
    result = _call(second, "get_document", {"document_id": doc_id})
    assert result["isError"] is True
    assert "not found" in result["content"][0]["text"]


@pytest.mark.django_db
def test_get_document_and_signer_status():
    server, _ = _make_server()
    doc = _create_doc(server)
    detail = _call_text(server, "get_document", {"document_id": doc["id"]})
    assert detail["id"] == doc["id"]
    assert detail["sealed_available"] is False
    signers = _call_text(server, "list_signers", {"document_id": doc["id"]})
    assert signers["signers"] == []
    sent = _call_text(
        server,
        "send_document",
        {"document_id": doc["id"], "sender_age_representation": True},
    )
    assert sent["document"]["status"] == "pending"
    assert sent["signers"][0]["status"] == "pending"
    # The whole send payload carries no signing link or token.
    assert "/s/" not in json.dumps(sent)
    assert "token" not in json.dumps(sent)
    signers = _call_text(server, "list_signers", {"document_id": doc["id"]})
    assert signers["signers"][0]["status"] == "pending"
    assert signers["signers"][0]["signed_at"] is None


@pytest.mark.django_db
def test_sealed_download_before_and_after_signing():
    server, _ = _make_server()
    doc = _create_doc(server)
    result = _call(
        server, "download_sealed_pdf", {"document_id": doc["id"]}
    )
    assert result["isError"] is True
    assert "not available yet" in result["content"][0]["text"]
    sent = _call_text(
        server,
        "send_document",
        {"document_id": doc["id"], "sender_age_representation": True},
    )
    session = SigningSession.objects.get(pk=sent["signers"][0]["id"])
    assert _sign_session(str(session.token)).status_code == 200
    result = _call(
        server, "download_sealed_pdf", {"document_id": doc["id"]}
    )
    assert result.get("isError") is not True, result
    blob = result["content"][1]
    assert blob["type"] == "blob"
    assert blob["mimeType"] == "application/pdf"
    assert base64.b64decode(blob["data"])[:5] == b"%PDF-"
    detail = _call_text(server, "get_document", {"document_id": doc["id"]})
    assert detail["status"] == "signed"
    assert detail["sealed_available"] is True


@pytest.mark.django_db
def test_cancel_document():
    server, _ = _make_server()
    doc = _create_doc(server)
    cancelled = _call_text(
        server, "cancel_document", {"document_id": doc["id"]}
    )
    assert cancelled["status"] == "cancelled"
    result = _call(
        server, "cancel_document", {"document_id": doc["id"]}
    )
    assert result["isError"] is True


@pytest.mark.django_db
def test_create_validates_its_arguments():
    server, _ = _make_server()
    result = _call(
        server,
        "create_document",
        {
            "title": "No file",
            "filename": "x.pdf",
            "file_base64": "!!!not-base64!!!",
            "signers": [{"email": "jane@example.com"}],
        },
    )
    assert result["isError"] is True
    assert "base64" in result["content"][0]["text"]
    result = _call(server, "get_document", {"document_id": "not-a-uuid"})
    assert result["isError"] is True
    assert "UUID" in result["content"][0]["text"]


# ---------------------------------------------------------------------------
# Authentication + limits
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_bad_key_fails_at_startup():
    with pytest.raises(ValueError, match="invalid API key"):
        McpServer("ss_doesnotexist0000000000")


@pytest.mark.django_db
def test_revoked_key_fails_at_startup():
    from django.utils import timezone

    account = _make_account()
    key, raw_key = ApiKey.generate(account, "revoked")
    key.revoked_at = timezone.now()
    key.save(update_fields=["revoked_at"])
    with pytest.raises(ValueError, match="invalid API key"):
        McpServer(raw_key)


@pytest.mark.django_db
def test_create_enforces_the_free_signer_cap():
    server, _ = _make_server()
    signers = [{"name": "", "email": f"s{i}@example.com"} for i in range(3)]
    result = _call(
        server,
        "create_document",
        {
            "title": "Too many",
            "filename": "x.pdf",
            "file_base64": base64.b64encode(make_pdf_bytes()).decode(),
            "signers": signers,
        },
    )
    assert result["isError"] is True
    assert "at most 2 signer(s)" in result["content"][0]["text"]


@pytest.mark.django_db
def test_management_command_requires_a_valid_key(monkeypatch):
    monkeypatch.delenv("SIGNSEEN_API_KEY", raising=False)
    with pytest.raises(CommandError, match="no API key"):
        call_command("mcp_server")
    with pytest.raises(CommandError, match="invalid API key"):
        call_command("mcp_server", api_key="ss_doesnotexist0000000000")


# ---------------------------------------------------------------------------
# stdio loop
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_serve_loop_answers_lines_and_skips_notifications():
    server, _ = _make_server()
    stdin = io.StringIO(
        '{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}}\n'
        '{"jsonrpc": "2.0", "method": "notifications/initialized"}\n'
        'not json\n'
        '{"jsonrpc": "2.0", "id": 2, "method": "tools/list"}\n'
    )
    stdout = io.StringIO()
    server.serve(instream=stdin, outstream=stdout)
    lines = [json.loads(line) for line in stdout.getvalue().splitlines()]
    assert [line["id"] for line in lines] == [1, None, 2]
    assert lines[0]["result"]["serverInfo"]["name"] == "signseen"
    assert lines[1]["error"]["code"] == -32700
    assert {t["name"] for t in lines[2]["result"]["tools"]} >= {
        "create_document",
        "list_documents",
        "get_document",
        "download_sealed_pdf",
    }
