# Two-step authentication

Accounts can add a second factor to sign-in: a TOTP code from an
authenticator app (Google Authenticator, Authy, 1Password, or any
TOTP app). It is optional - accounts without it sign in exactly as
before, with email/password or Google. API keys are a separate auth
path and never ask for a second factor.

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
until confirmation succeeds.

## Signing in with two-step on

After the password (or Google sign-in) checks out, the login page
asks for the authenticator code instead of signing straight in.
The first step returns a short-lived challenge token (10 minutes,
5 attempts); the code is presented with it, and only then is the
session token issued. Too many wrong codes invalidate the
challenge, and sign-in starts over from the password.

Lost the authenticator? Use a recovery code on the same screen
("Lost your authenticator? Use a recovery code"). Each recovery
code works once. If all recovery codes are spent as well, there is
no self-service way back in - contact support to verify the
account and reset two-step.

## Disabling two-step

Profile page -> Two-step authentication -> Disable two-step. It
asks for the second factor itself - the authenticator code, or a
recovery code - so a stolen session token alone cannot strip the
account's second factor. Disabling deletes the stored secret and
all recovery codes. Sign-in goes back to password-only.

New recovery codes: profile page -> Generate new recovery codes.
It needs a current authenticator code (a recovery code cannot mint
its own replacements) and the old codes stop working at once.

## How it is stored

- The TOTP secret is stored Fernet-encrypted under a key derived
  from the deployment's secret key (the same pattern as webhook
  signing secrets). Database access alone does not expose it.
- Recovery codes are stored as SHA-256 hashes only; the plaintext
  is shown once, at creation, and can never be recovered.
- Sign-in failures are rate-limited twice over: the existing
  password brute-force guard, plus at most 5 second-factor
  attempts per challenge token.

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
  (`REDIS_URL`) for the attempt limit to hold across workers.
