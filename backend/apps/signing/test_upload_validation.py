"""Upload magic-byte validation and converter hardening (#316).

The extension alone proves nothing: crafted bytes renamed to
.docx or .doc must be rejected before anything parses them, a
zip without word/document.xml is not a DOCX, and LibreOffice
converts with document macros refused.
"""

import io
import json
import zipfile
from unittest import mock

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from .convert import (
    ConversionError,
    convert_office_to_pdf,
    validate_document_bytes,
)
from .models import Document

OLE2 = bytes.fromhex("d0cf11e0a1b11ae1")
MZ_EXECUTABLE = b"MZ\x90\x00\x03\x00\x00\x00" + b"\x00" * 64
ELF_EXECUTABLE = b"\x7fELF\x02\x01\x01\x00" + b"\x00" * 64


def _zip_bytes(names):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        for name in names:
            archive.writestr(name, "<xml/>")
    return buf.getvalue()


def _upload(client, filename, data):
    return client.post(
        "/api/documents/",
        {
            "title": "Agreement",
            "sender_email": "s@example.com",
            "file": SimpleUploadedFile(filename, data),
            "signers": json.dumps(
                [{"name": "", "email": "jane@example.com"}]
            ),
        },
        format="multipart",
    )


@pytest.mark.parametrize(
    "data,suffix",
    [
        (MZ_EXECUTABLE, ".docx"),  # renamed executable
        (ELF_EXECUTABLE, ".docx"),
        (MZ_EXECUTABLE, ".doc"),
        (b"plain text, definitely not a document", ".docx"),
        (b"plain text, definitely not a document", ".doc"),
        (b"%PDF-1.7 renamed", ".docx"),  # a PDF is not a DOCX
        (OLE2 + b"\x00" * 64, ".docx"),  # a DOC is not a DOCX
        (_zip_bytes(["word/document.xml"]), ".doc"),  # nor the reverse
        (_zip_bytes(["readme.txt"]), ".docx"),  # zip, but no document
        (_zip_bytes(["[Content_Types].xml"]), ".docx"),
        (b"PK\x03\x04" + b"\x00" * 64, ".docx"),  # corrupt zip
        (b"not a pdf at all", ".pdf"),
        (b"", ".docx"),
        (b"", ".pdf"),
    ],
)
def test_validate_document_bytes_rejects_mismatched_content(data, suffix):
    with pytest.raises(ConversionError):
        validate_document_bytes(data, suffix)


@pytest.mark.parametrize(
    "data,suffix",
    [
        (b"%PDF-1.7\n...", ".pdf"),
        (OLE2 + b"\x00" * 64, ".doc"),
        (_zip_bytes(["[Content_Types].xml", "word/document.xml"]), ".docx"),
    ],
)
def test_validate_document_bytes_accepts_matching_content(data, suffix):
    validate_document_bytes(data, suffix)  # no raise


@pytest.mark.django_db
@pytest.mark.parametrize(
    "filename,data",
    [
        ("agreement.docx", MZ_EXECUTABLE),
        ("agreement.docx", _zip_bytes(["readme.txt"])),
        ("agreement.doc", ELF_EXECUTABLE),
        ("agreement.pdf", MZ_EXECUTABLE),
    ],
)
def test_upload_rejects_renamed_content(filename, data):
    response = _upload(APIClient(), filename, data)
    assert response.status_code == 400
    assert Document.objects.count() == 0


def test_converter_refuses_mismatched_bytes_before_soffice():
    with mock.patch("apps.signing.convert.subprocess.run") as run:
        with pytest.raises(ConversionError):
            convert_office_to_pdf(MZ_EXECUTABLE, "agreement.docx")
    assert run.call_count == 0


def test_converter_runs_with_macro_disabled_profile(tmp_path):
    """The profile handed to soffice carries MacroSecurityLevel 3
    (only trusted-location macros run, and the profile has none),
    and converter stderr never reaches the error message."""
    docx = _zip_bytes(["[Content_Types].xml", "word/document.xml"])
    seen = {}

    def fake_run(cmd, capture_output, timeout):
        profile_arg = next(
            a for a in cmd if a.startswith("-env:UserInstallation=")
        )
        profile_dir = profile_arg.split("=", 1)[1].removeprefix("file://")
        with open(
            f"{profile_dir}/user/registrymodifications.xcu"
        ) as f:
            seen["profile"] = f.read()
        seen["cmd"] = cmd
        outdir = cmd[cmd.index("--outdir") + 1]
        with open(f"{outdir}/input.pdf", "wb") as f:
            f.write(b"%PDF-1.7 converted")
        return mock.Mock(returncode=0, stderr=b"")

    with mock.patch(
        "apps.signing.convert.subprocess.run", side_effect=fake_run
    ):
        assert convert_office_to_pdf(docx, "agreement.docx").startswith(
            b"%PDF-"
        )
    assert "MacroSecurityLevel" in seen["profile"]
    assert "<value>3</value>" in seen["profile"]
    assert "--norestore" in seen["cmd"]


def test_converter_failure_hides_stderr():
    docx = _zip_bytes(["[Content_Types].xml", "word/document.xml"])
    failed = mock.Mock(
        returncode=1, stderr=b"parser exploded at /srv/private/path"
    )
    with mock.patch(
        "apps.signing.convert.subprocess.run", return_value=failed
    ):
        with pytest.raises(ConversionError) as excinfo:
            convert_office_to_pdf(docx, "agreement.docx")
    assert str(excinfo.value) == "document conversion failed"
    assert "/srv/private" not in str(excinfo.value)
