# 7. Subprocessors and integrations

**Status: Current.** "Subprocessor" here means any third party
that receives, stores, or processes user data on the service's
behalf, plus integrations the operator configures. All of the
below are optional except the hosting layer itself: with no keys
set, billing, Google sign-in, and the support chat are off and the
app runs free-tier only.

## Payment processing

| Party | Data shared | Notes | Evidence |
| --- | --- | --- | --- |
| Stripe | Subscription and payment events; Stripe customer id and subscription id stored locally. | Card details go directly to Stripe; SignSeen never sees or stores full card numbers. Stripe webhook signatures are verified with `stripe.Webhook.construct_event`. Billing endpoints answer 503 when no Stripe keys are configured. | `backend/config/settings.py` (`STRIPE_*`); `backend/apps/billing/views.py`; `frontend/app/privacy/page.tsx`. |

## Authentication

| Party | Data shared | Notes | Evidence |
| --- | --- | --- | --- |
| Google (Google sign-in) | The Google ID token, verified server-side; Google returns the verified email and name. | Only verified emails are accepted. Only when `GOOGLE_OAUTH_CLIENT_ID` is set; otherwise the endpoint answers 503. | `backend/apps/accounts/google_auth.py`; `backend/apps/accounts/views.py` (`google_login`). |

## Support

| Party | Data shared | Notes | Evidence |
| --- | --- | --- | --- |
| GoHighLevel (support chat widget) | Whatever the user types into the chat, and browser data per GoHighLevel's own policies. | Optional widget (`NEXT_PUBLIC_GHL_CHAT_WIDGET_ID`); loaded only when configured. The Privacy Policy notes GoHighLevel may set its own cookies when the chat is opened. | `frontend/app/privacy/page.tsx`; `docker-compose.prod.yml`; `docs/self-hosting.md`. |

## Email delivery

| Party | Data shared | Notes | Evidence |
| --- | --- | --- | --- |
| Operator's SMTP provider | Transactional mail: invites, signed copies, alerts, reminders, password resets (sender/recipient emails, document titles, signing links, reset links). | Provider is the operator's choice (`EMAIL_HOST` etc.). With no SMTP configured, mail is printed to the API server log instead and signers receive nothing. | `backend/config/settings.py` (`EMAIL_*`); `backend/apps/signing/notifications.py`; `docs/self-hosting.md`. |

## Hosting and infrastructure

The hosting layer depends on the deployment shape; each deploy doc
names its own providers:

| Deployment | Providers / services | Evidence |
| --- | --- | --- |
| Self-hosted (compose) | Operator's Linux host, Docker, Postgres 16, Redis, Caddy (Let's Encrypt certificates). | `docker-compose.yml`, `docker-compose.prod.yml`, `Caddyfile`, `docs/self-hosting.md`. |
| AWS | AWS (RDS Postgres, EFS, container hosting). | `docs/aws.md`. |
| GCP | Google Cloud (Cloud SQL Postgres). | `docs/gcp.md`. |
| Azure | Azure (Postgres Flexible Server). | `docs/azure.md`. |
| DigitalOcean | DigitalOcean (App Platform, dev or managed Postgres). | `docs/digitalocean.md`. |
| Railway | Railway (Postgres, persistent volume). | `docs/railway.md`. |
| Fly.io | Fly.io. | `docs/flyio.md`. |
| Vercel | Vercel hosts the Next.js web app only; the API, database, storage, and mail need a separate host. | `docs/vercel.md`. |

Let's Encrypt issues the TLS certificates Caddy provisions
automatically (`Caddyfile`, `docs/self-hosting.md`).

## Integrations the user configures

| Integration | Data shared | Notes | Evidence |
| --- | --- | --- | --- |
| Webhook endpoints (user-registered) | Event payloads: event type, document id, title, status, signer names/emails/statuses, timestamps. Never a signing link, session token, draft token, or secret. | The user chooses the URL and events; deliveries are HMAC-SHA256 signed with a 5-minute replay tolerance. Max 10 active endpoints per account. | `backend/apps/webhooks/events.py`; `backend/apps/webhooks/signing.py`; `docs/webhooks.md`. |
| Public API clients (user's own systems) | Whatever the API key holder requests: their account's documents, signers, and sealed PDFs. | Scoped to the key's account; per-key rate limits apply. | `backend/apps/publicapi/views.py`; `docs/openapi.yaml`. |
| MCP clients (user's AI assistant) | Same as the public API, via the same API key. Tool results never carry a session token or signing URL. | The key is verified before the server starts; the server runs over stdio on the user's machine. | `backend/apps/mcpserver/server.py`, `backend/apps/mcpserver/tools.py`; `docs/mcp-server.md`. |

## Not subprocessors

- LibreOffice / WeasyPrint document converters run inside the
  deployment (the intake converters); they send no data anywhere.
- Redis is a local cache inside the deployment, not a third party.

## Data-processing notes

- No data-processing agreement (DPA) text is included in this
  repository. Whether Stripe, Google, GoHighLevel, or a cloud host
  is covered by a DPA is a matter for the operator's contracts
  with those parties, not something this pack can state (see
  `09-gaps.md`, G9).
- The Privacy Policy's service-provider paragraph names cloud
  hosting (Google Cloud Platform), email delivery, payment
  processing (Stripe), and support tooling (GoHighLevel) as the
  hosted service's providers (`frontend/app/privacy/page.tsx`).
  That paragraph describes the hosted service; a self-hosted
  install's providers are whichever the operator chose.
