# Two-step authentication

Accounts can add a second factor to sign-in: a TOTP code from an
authenticator app (Google Authenticator, Authy, 1Password, or any
TOTP app). It is optional - accounts without it sign in exactly as
before, with email/password, Google, or single sign-on (SSO). With
it on, every first factor - password, Google, and SSO alike - is
followed by the second factor before a session token is issued.
API keys are a separate auth path and never ask for a second
factor.

## Setting it up

Profile page -> Two-step authentication -> Set up two-step
authentication.

1. Scan the QR code with the authenticator app, or type the secret
   in by hand. The app adds an entry for the account's email.
2. Enter the 6-digit code the app shows. That proves the app works
   and enables two-step.
3. Save the ten recovery codes shown once. Each works a single time,
   for signing in or for disabling two-step if the authenticator is
   lost. They are never shown again - generating a fresh set
   replaces the old ones.

Setup stays pending until the code is confirmed: starting setup
again replaces the pending secret, and nothing changes for sign-in
until confirmation succeeds. The confirmation code is spent by
confirming - it cannot be replayed at the next sign-in, so wait
for the app to show the next code there.

## Signing in with two-step on

After the password, Google sign-in, or SSO sign-in checks out, the
login page asks for the authenticator code instead of signing
straight in. The first step returns a short-lived challenge token
(10 minutes, 5 attempts); the code is presented with it, and only
then is the session token issued. Too many wrong codes invalidate
the challenge, and sign-in starts over from the first factor.

Wrong codes also count against the account, across challenges:
after 10 failed second-factor attempts the second factor locks
for 15 minutes. Starting over with a correct password, Google, or
SSO sign-in does not reset that count - only a successful second
factor does - so guesses cannot loop across fresh challenges.
During the lockout even a correct code is refused (HTTP 429) and
a recovery code presented then is not spent; wait for the window
to pass and sign in again. Isolated typos do not accumulate
forever: failures older than the lockout window stop counting.

Each authenticator code works once. A code that was already
accepted is rejected if presented again inside its validity
window; use the next code the app shows.

Lost the authenticator? Use a recovery code on the same screen
("Lost your authenticator? Use a recovery code"). Each recovery
code works once. If all recovery codes are spent as well, there is
no self-service way back in - contact support to verify the
account and reset two-step.

## Disabling two-step

Profile page -> Two-step authentication -> Disable two-step. It
asks for the second factor itself - the authenticator code, or a
recovery code - so a stolen session token alone cannot strip the
account's second factor. The same failure counter, lockout, and
single-use code rule as sign-in apply here, so a stolen session
cannot guess the factor either. Disabling deletes the stored
secret and all recovery codes. Sign-in goes back to first-factor
only.

New recovery codes: profile page -> Generate new recovery codes.
It needs a current authenticator code (a recovery code cannot mint
its own replacements), verified under the same counter, lockout,
and single-use rule, and the old codes stop working at once.

## How it is stored

- The TOTP secret is stored Fernet-encrypted under a key derived
  from the deployment's secret key (the same pattern as webhook
  signing secrets). Database access alone does not expose it.
- Recovery codes are stored as SHA-256 hashes only; the plaintext
  is shown once, at creation, and can never be recovered.
- Second-factor guessing is bounded per account, not just per
  challenge: at most 5 attempts per challenge token, and 10
  failed attempts across challenges lock the account's second
  factor for 15 minutes (both defaults tunable, below). The
  failure counter, lockout deadline, and last accepted TOTP
  timestep are stored on the account in the database, so they
  hold across API workers and restarts. The password
  brute-force guard is a separate limit on the first factor and
  does not reset the second-factor counter.

## Self-hosting notes

- `TWO_STEP_ENCRYPTION_KEY` (env): a Fernet key of its own for
  the TOTP secrets. When unset, the key is derived from
  `DJANGO_SECRET_KEY`, so a standard install needs no extra setup.
- Rotating the encryption key or `DJANGO_SECRET_KEY` orphans the
  stored TOTP secrets: affected accounts cannot sign in with the
  authenticator code until they re-run setup. Their recovery codes
  still work (they are hashed, not encrypted), so a locked-out
  account signs in with a recovery code, disables two-step, and
  sets it up again.
- `TWO_STEP_CHALLENGE_TTL_SECONDS` (default 600) and
  `TWO_STEP_MAX_CHALLENGE_ATTEMPTS` (default 5) tune the sign-in
  challenge. Challenge tokens live in the cache, so deployments
  with several API workers need the shared Redis cache
  (`REDIS_URL`) for a challenge issued by one worker to redeem on
  another.
- `TWO_STEP_MAX_FAILED_ATTEMPTS` (default 10) and
  `TWO_STEP_LOCKOUT_SECONDS` (default 900) tune the per-account
  second-factor lockout. The counter and lockout live in the
  database, so they hold across workers and restarts whether or
  not the shared cache is configured.
