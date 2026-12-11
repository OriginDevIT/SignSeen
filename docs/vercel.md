# Deploy the web app to Vercel

Vercel hosts the web app only: the Next.js frontend in `frontend/`.
It does not host the Django API, Postgres, Redis, or the uploaded
files - Vercel has no long-lived process to run gunicorn, no bundled
database for the API, and no persistent disk for media. So the order
matters: **provision the API first, then point the Vercel project at
it.** A Vercel deployment without a running API serves pages whose
sign-in, dashboard, and signing calls all fail.

## 0. Provision the API first

The API host owns everything the frontend does not:

| Dependency | Where it lives | What to provision |
|---|---|---|
| Django API | API host | A running SignSeen API (compose stack per [docs/self-hosting.md](self-hosting.md), or one of the one-click API deploys: #279 Railway ([docs/railway.md](railway.md)), #280 Render, #281 Fly.io ([docs/flyio.md](flyio.md)), #282 DigitalOcean App Platform ([docs/digitalocean.md](digitalocean.md))). Migrations run on API startup. |
| Database | API host | Postgres, via the API host (`DATABASE_URL` on the API side). The frontend never talks to the database, so the Deploy button provisions no Vercel Postgres store. |
| Storage | API host disk | Uploaded documents, evidence photos, and sealed PDFs live on the API host's disk (`MEDIA_ROOT`). Vercel's filesystem is ephemeral and the frontend stores nothing there. Free accounts are capped at 100 MB total storage, premium at 5 GB (enforced by the API). Documents are capped at 25 MB each. |
| Mail | API host SMTP | An SMTP account (`EMAIL_HOST` and friends on the API side) for signed-copy delivery and password resets. Without it, mail is only logged to the API console and **signers receive no copies**. |
| Cache | API host | Redis for the shared verify rate limiter and login-failure counter (the compose stacks provide it; without it the API falls back to a per-process cache). |

The daily lifecycle jobs also run on the API host, not on Vercel:
`cleanup_expired`, `send_expiry_alerts`, `send_signing_reminders`,
`enforce_billing_lifecycle`, `process_webhook_retries` - see
[docs/self-hosting.md](self-hosting.md) for the schedule.

## 1. One-click deploy

[![Deploy with Vercel](https://vercel.com/button)](https://vercel.com/new/clone?repository-url=https%3A%2F%2Fgithub.com%2FOriginDevIT%2FSignSeen&root-directory=frontend&env=NEXT_PUBLIC_API_URL%2CNEXT_PUBLIC_GOOGLE_CLIENT_ID%2CNEXT_PUBLIC_GHL_CHAT_WIDGET_ID&envDescription=SignSeen+on+Vercel+hosts+the+web+app+only.+Set+NEXT_PUBLIC_API_URL+to+your+already-running+SignSeen+API+first+-+see+docs%2Fvercel.md.+Google+sign-in+and+the+support-chat+widget+are+optional.&envLink=https%3A%2F%2Fgithub.com%2FOriginDevIT%2FSignSeen%2Fblob%2Fmain%2Fdocs%2Fvercel.md&project-name=signseen&repository-name=signseen)

The button clones this repository into your own GitHub account,
creates a Vercel project with Root Directory `frontend`, and prompts
for the environment variables in section 3 **before** the first build
- `NEXT_PUBLIC_*` values are baked into the built site, so they must
be set before building, not after.

## 2. Manual import

If you prefer the dashboard over the button:

1. In Vercel: **Add New... > Project > Import** this repository.
2. Set **Root Directory** to `frontend`. Vercel detects the framework
   preset as Next.js from `frontend/package.json`.
3. Leave the build, install, and output settings at their defaults.
   The project config in `frontend/vercel.json` pins the framework
   and mirrors the security headers from `frontend/next.config.ts`
   (Content-Security-Policy, `X-Content-Type-Options`,
   `Referrer-Policy`, `Permissions-Policy`, and framing denied
   except on `/embed/*`).
4. Add the environment variables from section 3, then **Deploy**.

## 3. Environment variables

Set these in the Vercel project settings (Production scope is enough
to start; add Preview scope too if preview deployments should talk
to the same API - see the preview note under Limits).

| Variable | Required | Value |
|---|---|---|
| `NEXT_PUBLIC_API_URL` | Yes | Public origin of your API, e.g. `https://api.example.com`. This is the only variable the frontend needs to work. |
| `NEXT_PUBLIC_GOOGLE_CLIENT_ID` | No | Same Google OAuth client ID as `GOOGLE_OAUTH_CLIENT_ID` on the API side. Leave unset for password-only sign-in; with no client ID the Google button is not offered. |
| `NEXT_PUBLIC_GHL_CHAT_WIDGET_ID` | No | GoHighLevel support-chat widget ID. Leave unset for no chat widget. |

`NEXT_PUBLIC_*` variables are inlined at build time. Changing one
later requires a redeploy to take effect. If `NEXT_PUBLIC_API_URL`
is unset at build time, the built site falls back to
`http://localhost:8000` and every API call fails in production - see
Troubleshooting.

## 4. Configure the API host for the Vercel origin

Two settings on the API side must name the Vercel URL (for example
`https://signseen.vercel.app` or your custom domain):

- `CORS_ALLOWED_ORIGINS` - add the Vercel origin. The API defaults
  to `http://localhost:3000,http://127.0.0.1:3000` only, so browsers
  block the frontend's calls until the Vercel origin is listed.
- `FRONTEND_URL` - set to the Vercel origin. The API builds signing,
  password-reset, and status links in emails from this value; left
  at its `http://localhost:3000` default, every emailed link points
  at localhost.

`DJANGO_ALLOWED_HOSTS` stays the API host's own hostname - the
Vercel origin never talks to Django directly by hostname.

## 5. Verify it works

1. Open the Vercel URL - the home page loads.
2. Sign up for a free account, then sign in again.
3. Upload a document and place a field - the draft saves.
4. Send it to a second email you control and complete the signing
   ceremony, including the witness photo if required.
5. Check the sealed PDF downloads and the public verify page accepts
   it.
6. If you configured SMTP, confirm the signer received the signed
   copy by email.

## Limits

- **Frontend only.** The API, database, storage, mail, and cron jobs
  all live on the API host (section 0). Vercel runs no part of them.
- **Framing denied except for the embed route.** Every page is
  served with `X-Frame-Options: DENY` and a CSP
  `frame-ancestors 'none'`, except `/embed/*`, which stays
  frameable by https parents so embedded signing
  ([docs/embedded-signing.md](embedded-signing.md)) keeps working
  inside a host application's iframe. `frontend/vercel.json`
  mirrors the security headers in `frontend/next.config.ts`.
- **Preview deployments share the API.** Every pull request gets a
  preview URL, and it talks to the same `NEXT_PUBLIC_API_URL` unless
  you override the variable for the Preview scope - so a preview
  deployment reads and writes the same production data. Treat
  preview URLs as production-adjacent, not as sandboxes.
- **Uploads go straight to the API.** The browser uploads documents
  and photos directly to `NEXT_PUBLIC_API_URL`, not through Vercel,
  so Vercel imposes no size cap on them beyond the API's own 25 MB
  per-document limit.
- **Build-time variables.** See section 3: changing a
  `NEXT_PUBLIC_*` variable needs a redeploy.

## Costs

Vercel bills the frontend hosting; the API host, database, SMTP
provider, and any custom domain are separate costs on top.

- **Hobby ($0)** is for personal, non-commercial projects only, with
  100 GB of data transfer a month and hard caps that cannot be raised
  by paying - a deployment that outgrows them pauses until the monthly
  reset or an upgrade. A business running SignSeen for paying
  customers needs Pro, not Hobby.
- **Pro ($20 per user per month when billed annually)** covers
  commercial use, with 1 TB of transfer a month and a $20 monthly
  usage credit toward overages.

Prices and allowances change; confirm the current figures at
<https://vercel.com/pricing> before budgeting. (Checked December
2026.)

## Troubleshooting

- **Pages load but sign-in / dashboard calls fail:** `NEXT_PUBLIC_API_URL`
  was unset or wrong at build time. Set it in the Vercel project
  settings and redeploy - editing the variable alone does not rebuild
  the site.
- **CORS errors in the browser console:** the Vercel origin is not in
  the API host's `CORS_ALLOWED_ORIGINS`. Add it and restart the API.
- **Emailed signing links point at localhost:** the API host's
  `FRONTEND_URL` is still its default. Set it to the Vercel origin.
- **Build fails with "No Output Directory" or wrong framework:** the
  project's Root Directory is not `frontend`. Fix it in the Vercel
  project settings (Build and Deployment) and redeploy.
- **Signers get no email:** SMTP is not configured on the API host -
  mail is only logged to the API console. Set `EMAIL_HOST` and friends
  on the API side.

## Fresh-account end-to-end test

Fresh-account end-to-end test: not yet run. The button, the
`frontend/vercel.json` config, and this guide have been validated
locally only (config parses, the button URL parameters check out,
the frontend production build passes). A full click-through from a
fresh Vercel account against a provisioned API host is still an
owner step.
