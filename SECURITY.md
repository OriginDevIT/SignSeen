# Security policy

## Reporting a vulnerability

Report suspected vulnerabilities by email to
support@getsignseen.com. A useful report includes:

- the affected version or deployment (hosted service, or a
  self-hosted install and its version),
- the steps needed to reproduce the issue,
- the impact observed or expected, and
- any proof-of-concept material, kept to the minimum needed to
  demonstrate the issue.

Reports sent to that address are not public. Vulnerability details
are not published before a fix is available, and reporter credit is
given only with the reporter's agreement.

## Supported versions

| Version | Supported |
| --- | --- |
| Latest release on the `main` branch | Yes |
| Older releases and pre-release builds | No |

Security fixes land on `main` first. Self-hosted installs get fixes
by updating to the latest `main` (see `docs/self-hosting.md`,
section 6). There are no backported fixes for older versions at
this stage of the project.

## Response expectations

- Acknowledgement of a report within 5 business days.
- An initial assessment (confirmed, not reproduced, or out of
  scope) within 10 business days of acknowledgement.
- Status updates at least every 14 days while a confirmed issue is
  open.
- A fix or a documented mitigation before public disclosure of the
  details, coordinated with the reporter where practical.

These are targets for a small open-source project, not a service
level agreement. There is no bug bounty program.

## Scope

In scope:

- The application code in this repository (`backend/`,
  `frontend/`).
- The deployment shapes in this repository (`docker-compose*.yml`,
  `Caddyfile`, and the deployment guides in `docs/`).
- The hosted service at getsignseen.com.

Examples of in-scope findings: authentication or authorization
bypass, access to another account's documents or signing sessions,
signature or audit-trail forgery, server-side request forgery,
injection, and stored cross-site scripting.

Out of scope:

- Findings that require a compromised host, a compromised
  operator account, or physical access.
- Denial of service through traffic volume alone.
- Missing hardening headers or TLS configuration findings on a
  self-hosted install that does not follow the deployment guides.
- Reports from automated scanners with no demonstrated impact.
- Social engineering, phishing, and physical attacks.
- Vulnerabilities in third-party services, reported to those
  services instead.
- Self-hosted installs running modified code or outdated versions.

## Good-faith research

Research that follows this policy is welcome: test only against
accounts and documents created for the test, access no other
person's data beyond the minimum needed to demonstrate an issue,
stop and report as soon as such access is shown to be possible,
and do not degrade service availability for others.

Good-faith research within these boundaries is treated as
authorized testing for the purpose of this policy, and no legal
action is taken over it. This statement covers only systems
operated for this project; it cannot authorize testing against
third-party services or infrastructure, and it does not waive any
rights outside its terms.

## Disclosure

Confirmed issues are fixed on `main` and described in the fixing
change once the fix is available. Details that would put
self-hosted installs at risk before operators can update are held
back until a fixed version is published.
