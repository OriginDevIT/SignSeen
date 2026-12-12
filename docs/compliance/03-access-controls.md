# 3. Access controls and authentication

**Status: Current**, except the limitations listed at the end.

## Who can do what

| Actor | Access | Evidence |
| --- | --- | --- |
| Sender (account holder) | Own documents, dashboard, billing, API keys, webhooks, two-step settings. The dashboard shows documents the account owns, plus a signed-documents list of documents the account signed as a signer - that list requires a verified email address: an unverified account sees an empty signed-documents list even when signer sessions match its email, because the archive is keyed by email address alone. | `backend/apps/signing/views.py` (dashboard list, owner checks at lines ~166, ~820, ~907); `backend/apps/accounts/views.py` (`me`, API-key and two-step endpoints). |
| Signer | No account. Access is by possession of the session token in the signing link, only while the session is pending, unexpired, and (in sequential mode) activated by earlier signers. | `backend/apps/signing/models.py`, `SigningSession.is_usable`; `backend/apps/core/authentication.py` (token-addressed endpoints use no DRF authentication). |
| Anonymous sender | Drafts and one-off sends keyed on sender email plus the draft token; the draft token is the anonymous sender's credential. | `backend/apps/signing/models.py` (draft token); `backend/apps/signing/limits.py` (email-keyed limits). |
| API client | The versioned public API (`/api/v1/`) as one account, via that account's API key. | `backend/apps/publicapi/authentication.py`, `backend/apps/publicapi/views.py`. |
| MCP client | The same public API, via the same API key; tools dispatch to the same views, so the same limits apply. | `backend/apps/mcpserver/tools.py`, `docs/mcp-server.md`. |
| Webhook receiver | Receives signed event payloads only; cannot call back into the API with the webhook secret. | `backend/apps/webhooks/signing.py`, `docs/webhooks.md`. |
| Operator / host | Full access to the host, database, media volume, and `.env` files. The self-hosting guide instructs restricting who can read `.env.prod` (`docs/self-hosting.md`). | Deployment docs. |

There is no role model beyond account vs. signer vs. anonymous
sender, and no admin interface: `django.contrib.admin` is not in
`INSTALLED_APPS`, and the `is_staff` / `is_superuser` flags on
`Account` are not used by any endpoint in this tree
(`backend/config/settings.py`, `backend/apps/accounts/models.py`).

## Authentication

| Mechanism | How it works | Evidence |
| --- | --- | --- |
| Email + password | Django auth; passwords must be at least 10 characters at signup and at reset. Passwords are stored as PBKDF2 hashes (see `02-encryption.md`). | `backend/apps/accounts/views.py` (`signup`, `password_reset_confirm`); `backend/config/settings.py` (`AUTH_USER_MODEL = "accounts.Account"`). |
| DRF token auth (sender sessions) | Login returns a token; the frontend stores it in `localStorage` (`frontend/lib/api.ts`). Logout deletes the token server-side. Password reset deletes all of the account's tokens. | `backend/apps/accounts/views.py` (`login`, `logout`, `password_reset_confirm`); `frontend/lib/api.ts`. |
| Two-step authentication (TOTP, optional) | After the first factor checks out, sign-in returns a short-lived, single-use challenge token (cached, 600 seconds, max 5 attempts); the second call presents the TOTP code or a recovery code. Required at every sign-in, including Google sign-in, once enabled. Ten single-use recovery codes; disabling two-step deletes all codes. | `backend/apps/accounts/two_step.py`; `backend/apps/accounts/views.py` (`login_two_step`, two-step setup/confirm/disable); `docs/two-step-authentication.md`. |
| Google sign-in (optional) | Google ID token verified against the configured client ID; only verified emails are accepted, and the email is the account key (a Google sign-in for an existing password account links to it). With no client ID configured the endpoint answers 503. New Google accounts get an unusable password. | `backend/apps/accounts/google_auth.py`; `backend/apps/accounts/views.py` (`google_login`); `backend/config/settings.py` (`GOOGLE_OAUTH_CLIENT_ID`). |
| Single sign-on via OIDC (optional) | Authorisation code flow with PKCE; RS256 ID token verified against the provider's JWKS. The email is the account key (an SSO sign-in for an existing password account links to it); the (provider, subject) pair is stored so a later sign-in resolves to the same account. A provider configured with enforcement refuses password and Google sign-in for its domain. New SSO accounts get an unusable password. SAML is not supported. | `backend/apps/accounts/sso.py`; `backend/apps/accounts/sso_views.py`; `backend/apps/accounts/models.py` (`SsoProvider`, `SsoIdentity`); `docs/single-sign-on.md`. |
| Password reset | Django default token generator with `PASSWORD_RESET_TIMEOUT` pinned to 86400 seconds, matching the 24 hours the reset email states (see `05-retention-deletion.md` and `09-gaps.md`, G15, closed). Same error for unknown email vs. wrong password at login (no account enumeration). | `backend/apps/accounts/views.py` (`password_reset`, `password_reset_confirm`, `login`). |
| Signing-session token | 64-character URL-safe random token per signer session; possession is the credential. Sessions refuse signatures past expiry (HTTP 410) and before earlier signers have signed in sequential mode. | `backend/apps/signing/models.py` (`generate_token`, `is_usable`). |
| Draft token | Random token per draft; authorizes draft edits, field placement, send, and discard without an account. Returned once at creation, never in list payloads; kept in the browser's `sessionStorage`. | `backend/apps/signing/models.py`; `frontend/lib/api.ts`. |
| API keys | `ss_`-prefixed, SHA-256 hash stored, max 10 active per account, revocation is a timestamp (revoked keys stay listed), rotation mints a fresh key. Presented as `Authorization: Bearer <redacted>` or `X-Api-Key`. An unknown, revoked, or wrong key answers the same generic 401. | `backend/apps/accounts/models.py`, `ApiKey`; `backend/apps/publicapi/authentication.py`. |
| Webhook secrets | `whsec_`-prefixed, Fernet-encrypted at rest, shown once at creation or rotation. Managed under the web login, never under an API key, so a leaked key cannot register an endpoint. | `backend/apps/webhooks/models.py`; `docs/webhooks.md`. |

## Abuse and rate controls - Current

| Control | Setting | Evidence |
| --- | --- | --- |
| Login brute-force guard | 10 failed attempts per email+IP in 15 minutes (900 s), then HTTP 429 until the window lapses. Defaults overridable by `LOGIN_MAX_FAILED_ATTEMPTS` / `LOGIN_FAILURE_WINDOW_SECONDS`. Counters live in the shared cache, so both gunicorn workers count together. | `backend/config/settings.py`; `backend/apps/accounts/views.py` (`login`). |
| Public verification rate limit | 1 request per minute, 20 per hour, per resolved client address. | `backend/config/settings.py` (`VERIFY_RATE_LIMIT_ENABLED`); `backend/apps/signing/verify.py`. |
| Public API rate limit | 100 requests per minute, 5000 per hour, per API key. Answers 429. | `backend/config/settings.py` (`API_KEY_RATE_LIMIT_MINUTE` / `_HOUR`); `backend/apps/publicapi/rate_limit.py`. |
| Two-step challenge attempts | Max 5 second-factor attempts per challenge token, then the sign-in must start over from the first factor. | `backend/config/settings.py` (`TWO_STEP_MAX_CHALLENGE_ATTEMPTS`); `backend/apps/accounts/two_step.py`. |
| Two-step per-account lockout and replay | Max 10 failed second-factor attempts per account across challenges and first-factor paths (password, Google, SSO), then the second factor locks for 900 s and attempts answer HTTP 429 without spending a recovery code. Defaults overridable by `TWO_STEP_MAX_FAILED_ATTEMPTS` / `TWO_STEP_LOCKOUT_SECONDS`. First-factor success does not reset the count; a successful second factor does. The counter, lockout deadline, and last accepted TOTP timestep are stored on the account row in the database, so they hold across workers and restarts. An already-accepted TOTP timestep is rejected on replay. Recovery codes are single-use, spent by a conditional update on the unused row. | `backend/config/settings.py`; `backend/apps/accounts/two_step.py` (`verify_second_factor`); `backend/apps/accounts/models.py`. |
| Client-IP handling | All rate limiters resolve the client address through one helper, in order: `CF-Connecting-IP` only when `TRUST_CF_CONNECTING_IP=1` (operator states Cloudflare is in front and overwrites the header; code default off), then `X-Forwarded-For` only when `TRUST_PROXY_FORWARDED_FOR=1` and the value parses as exactly one IP address (multi-value chains and unparsable values fall back; code default off, bundled compose overlays set it on because the bundled Caddy proxy overwrites the header with a single value), else the peer IP. A forwarded value that merely echoes an untrusted `CF-Connecting-IP` header is rejected, so a forged header cannot choose a rate-limit bucket while the Cloudflare flag is off. | `backend/apps/core/client_ip.py`; `backend/config/settings.py` (`TRUST_CF_CONNECTING_IP`, `TRUST_PROXY_FORWARDED_FOR`); `Caddyfile`; `docker-compose.prod.yml`; `docker-compose.staging.yml`. |
| Upload limits | Documents max 25 MB; images max 5 MB; intake type-checked to PDF/DOC/DOCX/URL. | `backend/apps/signing/views.py`; `docs/self-hosting.md` (security checklist). |
| URL-intake SSRF guard | Rendered URLs must resolve only to public addresses (loopback, private, link-local/metadata, reserved ranges refused); subresource fetches validated the same way; redirects refused. Residual risk (DNS rebinding between check and fetch) is documented, with egress firewall rules recommended as the outer layer. | `backend/config/settings.py` (`URL_FETCH_ALLOW_PRIVATE`); `docs/self-hosting.md` (security checklist). |
| CORS | Allowlist from `CORS_ALLOWED_ORIGINS` (default localhost:3000); the `x-draft-token` header is explicitly allowed for draft calls. | `backend/config/settings.py`. |
| Framing | `X-Frame-Options: DENY`. | `backend/config/settings.py`. |
| Webhook delivery signing | HMAC-SHA256 over `<timestamp>.<raw JSON body>`; receivers reject deliveries older than 5 minutes as replays. | `backend/apps/webhooks/signing.py`. |
| Stripe webhook | Signature verified with `stripe.Webhook.construct_event` using the configured webhook secret. | `backend/apps/billing/views.py` (`webhook`). |

## Tier and limit enforcement - Current

Free tier: 1 pending document at a time, 100 MB total storage,
2 signers per document (the second must be the sender), drafts
capped at 3. Premium: 5 GB storage by default, up to 20 signers
per document, drafts capped at 10. API keys capped at 10 per
account; webhook endpoints capped at 10 active per account.
Premium features gate on tier plus billing status in good standing
(suspended and paused accounts keep their documents but lose
premium features). Source: `backend/config/settings.py`
(`FREE_PENDING_DOC_LIMIT`, `FREE_DRAFT_LIMIT`,
`PREMIUM_DRAFT_LIMIT`, `FREE_STORAGE_BYTES`,
`PREMIUM_STORAGE_BYTES`), `backend/apps/signing/limits.py`,
`backend/apps/accounts/models.py` (`Account.is_premium`).

## Limitations and gaps

- **Stored files require authorization.** There is no public
  media route: original and sealed PDFs, witness photos, and
  signature images are served by the API only to the document
  owner, the draft-token holder, a signer session for the
  document, or through a short-lived signed download link. The
  only public stored file is a brand logo. See `09-gaps.md`,
  G10 (closed).
- **Login and account-change events are security-logged, not
  audit-chained.** They are written as structured security
  events, but that log has no hash chain, retention, or alerting
  (see `09-gaps.md`, G5). The hash-chained audit trail covers
  the signing ceremony only (see `04-audit-logging.md`).
- **Sender tokens live in `localStorage`.** Any script running in
  the web app's origin can read the sender token
  (`frontend/lib/api.ts`). There is no httpOnly-cookie session
  alternative in this tree.
- **No account lockout or alerting on repeated login failures**
  beyond the 15-minute throttle; no notification is sent to the
  account holder about failed sign-ins.
- **Document claiming requires a verified email address.** An
  unverified account claims nothing; owner-less documents attach
  only once the address is verified. See `09-gaps.md`, G16
  (closed).
- **Webhook delivery is SSRF-guarded.** Endpoint URLs must
  resolve only to public addresses at registration and at
  delivery, and redirects are refused. See `09-gaps.md`, G17
  (closed).
- **The SSO callback carries tokens in the URL fragment**, not
  the query string, keeping them out of server and proxy logs.
  See `09-gaps.md`, G18 (closed).
- **Passkeys are not implemented.** The session model reserves a
  `webauthn_credential_id` field for future passkey-bound sessions;
  it is unused in v1 (**Planned**, see `09-gaps.md`, G11).
