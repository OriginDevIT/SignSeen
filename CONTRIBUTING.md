# Contributing to SignSeen

SignSeen is GPL-3.0 open source (see [LICENSE](LICENSE)).
Contributions are accepted under the same license. The license
grants no trademark rights; see [TRADEMARK.md](TRADEMARK.md) for
permitted nominative use and naming expectations for forks and
hosted services.

## Development setup

The fastest path is the development compose stack:

```bash
docker compose up
```

- Web app: http://localhost:3000
- API: http://localhost:8000/api/health/
- Postgres: localhost:5432 (user/password/db: `signseen`)

The base compose stack is a development stack (Django dev server,
Next.js dev mode, a throwaway secret). It is never exposed to the
internet as-is; production uses the overlay in
[docs/self-hosting.md](docs/self-hosting.md).

For work on one side only, the README development section has the
per-side setup: a Python virtualenv for `backend/` (Django and
Django REST Framework) and `npm install` for `frontend/` (Next.js).

## Running tests

```bash
# Backend, from backend/ with the virtualenv active
python -m pytest

# Frontend, from frontend/
npm test
npm run build
```

CI runs the backend suite, the frontend suite and production
build, and a Playwright end-to-end suite against the compose test
stack on every pull request. A change is ready when the suites it
touches pass locally and CI is green.

New behavior comes with tests. A bug fix comes with a test that
fails without the fix. Wire-format changes (request or response
fields) are asserted at the wire level in the client test, not
only in the backend test.

## Issues and pull requests

- One issue per bug or feature, stated specifically: what happens,
  what should happen, and the evidence (file, endpoint, or steps).
- One pull request per issue. The pull request body states what
  changed and how it was verified, and references the issue it
  resolves with `Fixes #N` on its own line. A pull request
  references an issue only when it fully resolves that issue;
  larger work splits into sub-issues, each closed by its own pull
  request.
- Branches are short-lived and named for the change
  (`fix/<slug>`, `feat/<slug>`, `docs/<slug>`, `chore/<slug>`).
- Commit messages describe the change itself, in the imperative
  mood, with no attribution trailers.

## Content conventions

Repository content is about the code:

- No personal names or email addresses in code, comments, commit
  messages, issues, pull requests, or documentation. The published
  support address in the Terms and Privacy pages is the exception
  that already exists in the tree.
- No credentials, hostnames, or other deployment-specific values
  in the repository. Examples use placeholder values
  (`signseen.example.com` style); real values live in deployment
  environment files that are never committed.
- Documentation matches the code it describes. A claim about
  behavior cites the file that implements it, and planned work is
  labelled as planned, never stated as current.
- Hyphens only; no em dashes or en dashes.
- License references say GPL-3.0. There is no other license offer
  for this code.

## Security reports

Vulnerabilities are reported through the channel in
[SECURITY.md](SECURITY.md), not through public issues.

## Support

Code is not the only contribution. Voluntary financial support for
development, hosting, and maintenance is linked from the Sponsor
button on the repository and the Support section of the README.
