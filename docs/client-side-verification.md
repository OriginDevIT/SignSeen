# Client-side document verification

Anyone can check a sealed document on the `/verify` page without
sending its bytes to the server: choose **Check on this device**
instead of **Upload to server**. The document is parsed and hashed
in the browser; only identifiers and hashes travel to the server,
which runs the same audit-trail checks as the upload path. The two
paths agree on the same document by construction - they share the
trail-check code (`_verify_claims` in
`backend/apps/signing/verify.py`) - and the agreement is covered by
tests on genuine, tampered, forged, chain-broken, and double-sealed
files.

## How it works

1. The browser reads the PDF with a minimal parser
   (`frontend/lib/clientVerify.ts`): it walks the page tree in
   document order and reads only the content streams of each page.
   Image and font streams are never inflated, so a 15 MB file with
   large photos stays cheap to read.
2. From the last six pages it extracts the certificate claims: one
   section per signer, each carrying a document ID, a session ID,
   and an audit seal, plus the page the section was found on.
   Signer names and emails are never extracted.
3. The browser hashes the whole file with SHA-256 (WebCrypto) and
   sends one claim to `POST /api/verify/hash/`:
   `{sections, file_sha256, total_pages}`. No document bytes, no
   names, no emails, no document content.
4. The server runs the same checks as the upload endpoint against
   the audit trail and returns the same verdict shape: valid with
   document title, signed date, and signer count - or invalid with
   a reason category. The public verdict never exposes signer
   emails.

## What is checked locally, and what still needs the server

Checked in the browser:

- The file is a parseable PDF (magic bytes, page tree, content
  streams).
- The certificate pages are present and parse into complete
  sections (document ID, session ID, audit seal, page).
- The file's SHA-256, computed over the exact bytes held.

Still requires the server - the audit trail is the authority, and
it lives server-side:

- The claimed document and sessions exist in the trail.
- The claimed seal equals the stored `document.sealed` event hash.
- Every audit chain for the document recomputes clean (all
  sessions, not just the sealing one).
- The file hash equals the recorded `sealed_file.recorded` hash,
  i.e. the file is byte-identical to the sealed file.

## Why the audit chain is not recomputed locally

This is the finding the issue asked to record if full
client-side verification was not possible without weakening the
check. Recomputing the chain in the browser would need the full
event list - event types, payloads, timestamps, and hashes - and
audit payloads carry signer names, signer emails, and field
values. Shipping them to a public, unauthenticated client would
leak signer PII to anyone holding a document ID, so the chain
stays server-side. The hash endpoint still runs the full chain
recompute on every claim, so the verdict is exactly as strong as
the upload path's: what moved to the browser is the parsing and
the hashing, not the trust decision.

## What an attacker can and cannot forge

| Attack | Outcome |
| --- | --- |
| Copy a genuine certificate page into a different document | Invalid (`file_altered`): the seal matches, but the file hash does not match the recorded sealed-file hash. |
| Write a certificate with a made-up seal or IDs | Invalid (`seal_mismatch` / `not_a_signseen_document`): the seal is compared against the stored `document.sealed` hash, never against what the file claims. |
| Change one byte of a sealed file (original pages, certificate, or trailing garbage) | Invalid (`file_altered`): the file hash no longer equals the recorded hash. |
| Tamper with an audit event after sealing | Invalid (`chain_broken`): the server recomputes every session's chain on every claim. |
| Present a genuine sealed file, or an exact copy of one | Valid - same as the upload path. A copy verifies as valid; the check proves genuineness, not uniqueness. |
| Submit a claim with a false file hash | The endpoint trusts the claimant's hash, because the claimant is the verifier: the binding between hash and bytes happens in the verifier's own browser, over the bytes the verifier holds. A claim computed by someone else proves only what that someone asserts - the same trust as them showing you a verdict directly. |
| Intercept or rewrite the claim in transit | The claim travels over TLS, exactly like the upload. Without TLS, either path is forgeable by a network attacker; with it, a rewritten claim can only turn a valid verdict invalid (a seal or hash that no longer matches), never forge validity without the genuine bytes. |

## Why the bytes staying local does not weaken the check

The server never needed the bytes - only two things derived
from them: the claims printed on the certificate, and the file's
hash. The claims are visible to anyone holding the file, and the
hash is a one-way fingerprint: SHA-256 preimage resistance means
the recorded file hash identifies the sealed bytes as strongly
as the bytes themselves. Every authoritative comparison - seal
against the trail, chain recompute, file hash against the
recorded hash - happens server-side, on data the client cannot
influence except by holding the genuine bytes. Keeping the bytes
local removes a privacy exposure without removing any check.

## Limitations

- The browser needs a secure context (https or localhost) for
  WebCrypto, and `DecompressionStream` for FlateDecode content
  streams. Both are present in current browsers.
- The parser is minimal: encrypted PDFs, object streams
  (compressed xref), and content filters other than FlateDecode
  are not supported. Such a file is never reported invalid on
  this path - the page says the file could not be read on this
  device and offers the upload check instead.
- A file sealed twice (an already-sealed PDF sealed again) is
  scoped by the recorded original page count, exactly as the
  upload path scopes it; the client sends the page each section
  was found on so the server can make the same cut.
- The same per-IP rate limits apply as on the upload endpoint:
  one verification per minute, 20 per hour. Malformed claims are
  rejected before the limiter runs and consume nothing.
