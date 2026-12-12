# Single sign-on (SSO) via OpenID Connect

Organisations that run a central identity provider can sign in to
SignSeen with it, instead of a password. SSO is OIDC only: the
authorization code flow with PKCE, RS256 ID tokens verified against
the provider's JWKS. SAML is not supported - it needs a separate
XML-security build; the identity link table is protocol-agnostic,
so a SAML handler can reuse it later.

## Setting up a provider

Providers are configured by the deployment operator, in the
database - there is no admin UI and no self-service setup, so a
random account cannot point sign-in at its own provider. Use the
management command, run from `backend/`:

```sh
python manage.py configure_sso_provider \
  --issuer https://login.microsoftonline.com/<tenant>/v2.0 \
  --name "Acme Corp" \
  --client-id <application-id> \
  --client-secret <client-secret> \
  --domain acme.example
```

First register an application at the provider and copy the issuer,
client id, and client secret from there:

| Provider | Issuer | Notes |
| --- | --- | --- |
| Entra ID (Azure AD) | `https://login.microsoftonline.com/<tenant>/v2.0` | Application (client) id and a client secret from App registrations. |
| Okta | `https://<domain>.okta.com` | Application id and client secret from the Okta application. |
| Google Workspace | `https://accounts.google.com` | OAuth client id and secret from Google Cloud console. This is separate from the built-in Google sign-in button, which uses `GOOGLE_OAUTH_CLIENT_ID`. |
| Keycloak | `https://<host>/realms/<realm>` | Client id and secret from the realm client. |

Every provider needs the same redirect URI registered at the
provider, or the provider refuses the sign-in:

```
<API base URL>/api/auth/sso/callback/
```

For the standard deployment that is
`https://<DOMAIN>/api/auth/sso/callback/`. The backend builds the
redirect URI from the incoming request, so deployments behind a
proxy must pass the public host and scheme through
(`DJANGO_BEHIND_TLS_PROXY=1` in the standard Caddy setup).

The command matches providers by issuer: re-running it for the
same issuer updates that provider instead of creating a duplicate.
`--client-secret` can be omitted if the secret is in the
`SSO_CLIENT_SECRET` environment variable for that command run
instead, so it need not land in shell history. That variable is
one-time input to this command, not a runtime setting: the running
API never reads it, and the stored secret lives encrypted in the
database; omitting both on an update keeps the stored
secret, and `--clear-secret` removes it for public clients (no
secret at the code exchange). `--deactivate` hides a provider from
the login page; `--activate` shows it again.

`SSO_ENCRYPTION_KEY`, when set, is the Fernet key that encrypts
stored client secrets; otherwise the key is derived from
`DJANGO_SECRET_KEY` (the same pattern as two-step and webhook
secrets), so database access alone does not expose them.

## Signing in

The login page lists every active provider as a "Continue with
\<name\>" button, above the password form. The button is a plain
link to the backend, which redirects the browser to the provider;
the provider sends the browser back to the callback, and the
frontend callback page (`/login/sso`) stores the session token
exactly like any other login. The token travels in the URL
fragment, not the query string, and the callback page clears the
fragment from browser history as soon as it reads it.

## Attribute mapping

The ID token is the whole identity - nothing else from the
provider is trusted:

| ID-token claim | How it is used |
| --- | --- |
| `sub` | The identity link: the (provider, subject) pair is stored and maps to exactly one account. |
| `email` | The account key, lowercased. The sign-in links to the account with this email, or creates one. |
| `email_verified` | Must be exactly `true`. An absent or `false` claim rejects the sign-in: account creation, linking, and document claiming key on the email address, so the provider has to assert the address is verified. Configure the provider to include the claim (some providers only emit it when the email scope or a claim mapping asks for it). |
| `name` | Seeds the account name, but only for a newly created account - an existing account keeps its name. |
| `iss`, `aud`, `exp`, `iat`, `nonce` | Must match the configured issuer, the configured client id, the current time (60 seconds of clock skew tolerated), and the nonce sent with the sign-in request. Only RS256 signatures are accepted. |

## Account linking

An SSO sign-in for an existing password account links to that
account - same id, tier, and document library - instead of
creating a duplicate, exactly like Google sign-in. The (provider,
subject) link is then recorded, so later sign-ins resolve to the
same account.

One case changes the existing account. If the account's email
address is not yet verified, its password was set without proof
of control of the inbox, so an SSO sign-in that proves control
of the address adopts the account: the existing password is made
unusable, every existing session token for the account is
deleted, and the address is marked verified. The sign-in then
continues as normal - a fresh session token is issued, after the
two-step check below when two-step authentication is on. The
account holder can set a new password later through the normal
password-reset email, unless enforcement is on. Google sign-in
adopts an unverified password account the same way. An account
whose email address is already verified is unchanged: a password
the verified owner set stays valid, and existing session tokens
are kept.

Two cases are refused rather than guessed at:

- The provider asserts a different email for an already-linked
  subject (an email reassigned at the provider must not take over
  another account).
- The account is already linked to a different subject at the same
  provider (two provider users claiming one email).

Both answer on the callback page with a message to contact
support; no account is created or changed.

A new SSO account is created with an unusable password. The
account holder can set a password later through the normal
password-reset email, and then sign in with it - unless
enforcement is on (below).

Accounts with two-step authentication on are not exempt: after the
provider checks out, the callback page asks for the authenticator
code (or a recovery code) before the session token is issued,
exactly like password and Google sign-in.

## Enforcing the organisation's provider

Add `--domain` and `--enforce` to the command:

```sh
python manage.py configure_sso_provider \
  --issuer https://login.microsoftonline.com/<tenant>/v2.0 \
  --domain acme.example --enforce
```

While enforcement is on, password sign-in and Google sign-in for
`@acme.example` are refused with a message naming the provider,
and an SSO sign-in for that domain through any other provider is
refused the same way. Enforcement is by email domain, so it
applies to accounts created before it was switched on as well as
after. `--no-enforce` turns it off (the provider stays available
as a button); `--deactivate` removes the button as well.

## When the provider is unavailable

- The provider cannot be reached at sign-in start: the login
  answers 502 ("the identity provider could not be reached - try
  again later"). No account state changes.
- The provider answers but the response cannot be verified (bad
  signature, wrong audience, expired token, stale state): the
  callback page shows a short generic error and a link back to
  log in. The detail stays in the server log.
- The user cancels at the provider (access denied): the callback
  page says sign-in was cancelled there.
- Sign-in attempts are single-use by construction: state is
  signed and expires after 10 minutes
  (`SSO_STATE_TTL_SECONDS`), the PKCE verifier travels inside
  that state, and the ID-token nonce must be present and match the
request.

Password sign-in keeps working while the provider is down, unless
enforcement is on for the account's domain. In that case the
accounts are locked out until the provider returns or an operator
restores access - turn enforcement off or deactivate the provider
with the command (`--no-enforce` / `--deactivate`), after which
password sign-in works again for accounts that have a password.
SSO-created accounts without one set it through the password-reset
email. There is no self-service way around enforcement; that is
the point of it.

## How it is stored

- `SsoProvider`: issuer, client id, Fernet-encrypted client
  secret, domain, enforcement flag, active flag.
- `SsoIdentity`: one row per (account, provider, subject), unique
  on (provider, subject).
- No provider tokens are stored: the access token from the code
  exchange is discarded, and only the verified ID-token claims
  are used.
