# MCP server

SignSeen speaks the Model Context Protocol (MCP) over stdio, so an
AI assistant can act on the product directly: create a document,
send it, check document and signer status, and download the sealed
PDF - without driving the web UI.

The server is a thin wrapper over the versioned public API
(`docs/openapi.yaml`): every tool call dispatches to the same
endpoint the HTTP API runs, with the same API key, so the same
authentication, signer caps, draft / pending / storage limits, and
per-key rate limits apply exactly as on the web. Nothing here
re-implements a limit.

The dispatch is in-process, not over HTTP: the server builds each
request with Django REST Framework's `APIRequestFactory` and calls
the API view directly in the same Python process. It therefore
acts on whichever database and file storage that process's
environment points at - it never connects to a SignSeen server
over the network. The API key is verified against that database
at startup, so the key, the account, and the documents all have
to live in the database the process is configured for. A
hosted-service account cannot use this server as-is: there is no
setting that points it at the hosted service, and a configuration
that sets only `SIGNSEEN_API_KEY` (like the minimal example below,
taken on its own) falls back to a local SQLite database file
(`backend/db.sqlite3`) that does not contain the hosted account
or its key, so startup fails - an invalid-key error against a
migrated local database, or a missing-table error if the local
database was never migrated. This
server is for self-hosted deployments, run with the deployment's
own environment (below).

## Setup

1. Create an API key on the account page (API keys section). The key
   is shown once - copy it now. It is scoped to your account: the
   server can only see and act on that account's documents.
2. Run the server from the backend directory:

   ```bash
   cd backend
   SIGNSEEN_API_KEY=ss_... python manage.py mcp_server
   ```

   Or pass the key as a flag: `python manage.py mcp_server
   --api-key ss_...`. The key is verified before the server starts,
   so a missing or invalid key fails the command instead of
   starting a server that cannot do anything.
3. Point your MCP client at it as a stdio server. For Claude
   Desktop, add to the MCP settings file:

   ```json
   {
     "mcpServers": {
       "signseen": {
         "command": "python",
         "args": ["manage.py", "mcp_server"],
         "cwd": "/path/to/SignSeen/backend",
         "env": {
           "SIGNSEEN_API_KEY": "ss_..."
         }
       }
     }
   }
   ```

   The server reads JSON-RPC from stdin and writes replies to
   stdout; the ready banner goes to stderr so stdout stays clean
   protocol. No new dependency is needed: the protocol is plain
   JSON-RPC on the standard library.

The `env` block above is not a complete configuration on its
own. The process needs the same environment as the deployment's
API, because it is the API, running in-process:

- `DATABASE_URL` - the deployment's Postgres database. Without
  it the process falls back to a local SQLite file
  (`backend/db.sqlite3`), which is a different database: the
  deployment's API key will not verify against it and none of
  the deployment's documents will be visible.
- `DJANGO_SECRET_KEY` - the deployment's secret. Webhook, SSO,
  and two-step secrets are encrypted with keys derived from it
  unless their own `*_ENCRYPTION_KEY` variables are set, so a
  different secret cannot read the deployment's stored secrets.
  With `DJANGO_DEBUG=0` the process also refuses to start
  without a generated secret of at least 32 characters and an
  explicit `DJANGO_ALLOWED_HOSTS` list, exactly like the API.
- `FRONTEND_URL` - the public web origin. Signing links in
  invite emails are built from it; without it they point at
  `http://localhost:3000`.
- `EMAIL_BACKEND` / `EMAIL_HOST` and friends - the deployment's
  SMTP settings. Sending a document through the MCP server
  emails signer invites from this process; with no SMTP
  configured the mail is only logged and signers receive
  nothing.
- `REDIS_URL` - the deployment's shared cache, when one is
  configured, so per-key rate limits count together with the
  API workers instead of in this process alone.
- Access to the deployment's media files. Uploads, sealed PDFs,
  and evidence images live on local disk under `backend/media/`
  relative to the backend directory, so the process must run
  where that directory is the deployment's media storage (the
  same host or container volume), or document downloads will
  not find their files.

In practice that means running the command inside the
deployment's own environment - for the compose stack, inside
the API container or with the same `.env` file loaded - and
passing the full set of variables through the MCP client's
`env` block, not only `SIGNSEEN_API_KEY`. No separate API
server needs to be running, but the database, cache, mail, and
media storage it uses are the deployment's.

## Tools

| Tool | What it does |
| --- | --- |
| `create_document` | Create a draft from a PDF, DOC, or DOCX file (base64-encoded, max 25 MB) with a title and a signer list of `{name, email}`. Optional: `signing_mode` (`parallel` / `sequential`), `sender_email` (must match the key's account email), `signing_deadline`, `photo_required`, `reminders_enabled`. |
| `list_documents` | List the account's documents, newest first, paginated (50 per page by default, 100 at most). Optional `status` filter: `draft`, `pending`, `signed`, `expired`, `cancelled`. |
| `get_document` | One document with its status and every signer's status, including whether the sealed PDF is available. |
| `list_signers` | A document's signers with status, order, and `signed_at`. |
| `send_document` | Send a draft for signature. |
| `download_sealed_pdf` | The sealed PDF for a signed document, as a base64-encoded PDF blob. Fails until the document is signed. |
| `cancel_document` | Cancel (void) a draft or pending document. Pending signing links stop working. |

## Example prompts

- "Send the attached NDA to jane@example.com for signature and
  tell me when she signs it." (create, then send, then poll
  `get_document` / `list_signers`.)
- "Which of my documents are still waiting for a signature?"
  (`list_documents` with `status: pending`.)
- "Has everyone signed the employment contract yet?" (find it with
  `list_documents`, then `list_signers`.)
- "Download the sealed PDF for the signed lease."
  (`download_sealed_pdf` once `get_document` shows `signed`.)

## Limits and privacy

- The same limits as the web product and the public API: free
  allows at most 2 signers per document (the second must be the
  sender) and 1 pending document; Premium allows up to 20 signers
  per document. Draft caps are 3 (free) / 10 (Premium). API keys
  are rate-limited per key: 100 requests per minute, 5000 per hour.
  At most 10 active API keys per account.
- Signing links are never exposed through the MCP server. No tool
  result carries a session token or a signing URL: the sender signs
  through the web dashboard, and signers use the links emailed to
  them. A key can create, send, and track documents, but it can
  never hand out a link to sign as someone else.
- A document owned by another account answers the same "not found"
  as a missing one, so document ids never leak across accounts.
- Revoke a key on the account page (API keys section) to cut off an
  MCP client immediately; rotate keys the same way.

## License

SignSeen is open source under the GNU General Public License v3.0 -
see [LICENSE](../LICENSE).
