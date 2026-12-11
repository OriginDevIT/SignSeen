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

## Setup

1. Create an API key in the dashboard (API keys section). The key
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

Self-hosted deployments run the same command against their own
backend; the server talks to the API in-process, so no separate
API server needs to be running.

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
- Revoke a key in the dashboard (API keys section) to cut off an
  MCP client immediately; rotate keys the same way.

## License

SignSeen is open source under the GNU General Public License v3.0 -
see [LICENSE](../LICENSE).
