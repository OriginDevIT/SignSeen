"""Document intake conversions.

- Office docs (.doc/.docx) -> PDF via headless LibreOffice.
- Web pages (URL) -> PDF via WeasyPrint (static HTML/CSS; JS-heavy pages
  render partially - documented limitation, not a bug).

Both paths are verified against real binaries (see tests).
"""

import io
import logging
import os
import subprocess
import sys
import tempfile
import zipfile

from django.conf import settings
from weasyprint import HTML
from weasyprint.urls import URLFetcher

from apps.core.urlguard import PublicURLError
from apps.core.urlguard import validate_public_url as _validate_public_url

log = logging.getLogger(__name__)

SOFFICE_TIMEOUT_SECONDS = 120


class ConversionError(Exception):
    pass


# Magic bytes per accepted extension (#316). The extension alone
# proves nothing: arbitrary bytes renamed to .docx must not reach
# the LibreOffice parser.
_PDF_MAGIC = b"%PDF-"
_DOC_MAGIC = bytes.fromhex("d0cf11e0a1b11ae1")  # OLE2 compound file
_DOCX_MAGIC = b"PK\x03\x04"  # zip container


def validate_document_bytes(data: bytes, suffix: str) -> None:
    """Raise ConversionError unless the bytes match the extension:
    PDF header, DOC OLE2 signature, or a DOCX zip container that
    actually carries word/document.xml (a renamed zip or
    executable is not a document)."""
    if suffix == ".pdf":
        if data[: len(_PDF_MAGIC)] != _PDF_MAGIC:
            raise ConversionError("file must be a PDF")
        return
    if suffix == ".doc":
        if data[: len(_DOC_MAGIC)] != _DOC_MAGIC:
            raise ConversionError(
                "file content does not match the .doc extension"
            )
        return
    if suffix == ".docx":
        if data[: len(_DOCX_MAGIC)] != _DOCX_MAGIC:
            raise ConversionError(
                "file content does not match the .docx extension"
            )
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                names = archive.namelist()
        except zipfile.BadZipFile:
            raise ConversionError(
                "file content does not match the .docx extension"
            )
        if "word/document.xml" not in names:
            raise ConversionError(
                "file content does not match the .docx extension"
            )
        return
    raise ConversionError(f"unsupported office format: {suffix or '(none)'}")


# Per-conversion LibreOffice profile: macro security at the
# strictest level (3 = only macros from trusted locations run, and
# the profile has none), so a document carrying auto-run macros
# converts as inert content. Written into the private profile
# before soffice starts; headless conversion has no prompt to
# answer, so the level is the whole policy.
_MACRO_SECURITY_PROFILE = """<?xml version="1.0" encoding="UTF-8"?>
<oor:items xmlns:oor="http://openoffice.org/2001/registry" xmlns:xs="http://www.w3.org/2001/XMLSchema" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
 <item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="MacroSecurityLevel" oor:op="fuse"><value>3</value></prop></item>
</oor:items>
"""


def _write_macro_disabled_profile(profile_dir: str) -> None:
    user_dir = os.path.join(profile_dir, "user")
    os.makedirs(user_dir, exist_ok=True)
    with open(
        os.path.join(user_dir, "registrymodifications.xcu"), "w"
    ) as f:
        f.write(_MACRO_SECURITY_PROFILE)


def convert_office_to_pdf(data: bytes, filename: str) -> bytes:
    """Convert .doc/.docx bytes to PDF. Raises ConversionError on failure."""
    suffix = os.path.splitext(filename)[1].lower()
    if suffix not in (".doc", ".docx"):
        raise ConversionError(f"unsupported office format: {suffix or '(none)'}")
    validate_document_bytes(data, suffix)

    with tempfile.TemporaryDirectory() as tmp:
        src = os.path.join(tmp, f"input{suffix}")
        with open(src, "wb") as f:
            f.write(data)
        # A private user profile per conversion: concurrent workers must not
        # share LibreOffice's default profile (it refuses a second instance).
        # The profile also carries the macro-disabled policy above.
        profile_dir = os.path.join(tmp, "profile")
        _write_macro_disabled_profile(profile_dir)
        profile = f"file://{profile_dir}"
        try:
            proc = subprocess.run(
                [
                    "soffice",
                    "--headless",
                    "--nologo",
                    "--norestore",
                    f"-env:UserInstallation={profile}",
                    "--convert-to",
                    "pdf",
                    "--outdir",
                    tmp,
                    src,
                ],
                capture_output=True,
                timeout=SOFFICE_TIMEOUT_SECONDS,
            )
        except subprocess.TimeoutExpired:
            raise ConversionError("document conversion timed out")
        if proc.returncode != 0:
            # Converter stderr can carry filesystem paths and parser
            # detail: server log only, never the API response.
            log.warning(
                "document conversion failed: %s",
                proc.stderr.decode(errors="replace")[-500:],
            )
            raise ConversionError("document conversion failed")
        out = os.path.join(tmp, "input.pdf")
        if not os.path.exists(out):
            raise ConversionError("document conversion produced no output")
        with open(out, "rb") as f:
            pdf_bytes = f.read()
        if pdf_bytes[: len(_PDF_MAGIC)] != _PDF_MAGIC:
            raise ConversionError("document conversion produced no output")
        return pdf_bytes


def validate_public_url(url: str) -> None:
    """SSRF guard for server-side URL fetching (issue #39, #312).

    The check itself lives in apps.core.urlguard so webhook
    delivery shares it; this wrapper keeps the ConversionError
    contract the intake views already handle.
    """
    try:
        _validate_public_url(url)
    except PublicURLError as exc:
        raise ConversionError(str(exc)) from exc


class _GuardedURLFetcher(URLFetcher):
    """WeasyPrint fetcher that validates every fetched URL (including
    subresources) and refuses redirects - a public page redirecting to
    an internal address is the classic SSRF bypass, so the URL given
    must be the final one."""

    def __init__(self):
        super().__init__(
            allow_redirects=False, allowed_protocols={"http", "https"}
        )

    def fetch(self, url, headers=None):
        validate_public_url(url)
        return super().fetch(url, headers=headers)


def _render_url_to_pdf_sync(url: str) -> bytes:
    """Direct WeasyPrint render; runs in the child process (see below)."""
    validate_public_url(url)
    try:
        return HTML(url=url, url_fetcher=_GuardedURLFetcher()).write_pdf()
    except ConversionError:
        raise
    except Exception as exc:
        raise ConversionError(f"could not render page: {exc}")


def render_url_to_pdf(url: str) -> bytes:
    """Render a web page URL to PDF, bounded by an overall timeout.

    The render runs in a child process so a slow page can actually be
    killed: a timed-out render thread would keep consuming CPU on the
    box. On timeout the child is killed and this raises ConversionError,
    which the view turns into a clean 400 instead of a hung request.
    """
    validate_public_url(url)
    timeout = getattr(settings, "URL_RENDER_TIMEOUT_SECONDS", 60)
    cmd = [
        sys.executable,
        str(settings.BASE_DIR / "manage.py"),
        "render_url_pdf",
        url,
    ]
    # The settings module rarely survives into the process environment
    # under test runners; fall back to manage.py's default. Settings
    # the child render depends on are passed explicitly too, so an
    # in-process override (e.g. in tests) reaches the child.
    env = {
        **os.environ,
        "DJANGO_SETTINGS_MODULE": os.environ.get("DJANGO_SETTINGS_MODULE")
        or "config.settings",
        "URL_FETCH_ALLOW_PRIVATE": (
            "1" if getattr(settings, "URL_FETCH_ALLOW_PRIVATE", False) else "0"
        ),
    }
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        raise ConversionError("page took too long to render")
    if proc.returncode != 0:
        log.warning(
            "url render child failed for %s: %s",
            url,
            proc.stderr.decode(errors="replace")[-500:],
        )
        raise ConversionError("could not render page")
    return proc.stdout
