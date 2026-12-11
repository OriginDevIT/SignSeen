"""Create or update an OpenID Connect identity provider (#263).

Providers are configured by the deployment operator, not by
self-service - there is no admin UI in this deployment, so this
command is the setup path (see docs/single-sign-on.md). Providers
are matched by issuer: re-running the command for an issuer
updates that provider instead of creating a duplicate.

The client secret is passed with --client-secret, or read from the
SSO_CLIENT_SECRET environment variable when the flag is absent, so
it need not land in shell history. Omitting both on an update
keeps the stored secret; --clear-secret removes it (public
client). --enforce needs --domain: enforcement is by email domain,
and an enforcing provider without a domain would match nobody.
"""

import os

from django.core.management.base import BaseCommand, CommandError

from apps.accounts.models import SsoProvider


class Command(BaseCommand):
    help = "Create or update an OIDC single sign-on provider (#263)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--issuer",
            required=True,
            help="Provider base URL, e.g. "
            "https://login.microsoftonline.com/<tenant>/v2.0",
        )
        parser.add_argument(
            "--name",
            help="Display name shown on the login page, e.g. Acme Corp",
        )
        parser.add_argument(
            "--client-id",
            help="OIDC client id (application id) at the provider",
        )
        parser.add_argument(
            "--client-secret",
            default=None,
            help="OIDC client secret (or set SSO_CLIENT_SECRET)",
        )
        parser.add_argument(
            "--clear-secret",
            action="store_true",
            help="Remove the stored client secret (public client)",
        )
        parser.add_argument(
            "--domain",
            default=None,
            help="Email domain this provider serves, e.g. acme.example",
        )
        parser.add_argument(
            "--enforce",
            action="store_true",
            help="Require this provider for the domain: password and "
            "Google sign-in for that domain are refused",
        )
        parser.add_argument(
            "--no-enforce",
            action="store_true",
            help="Turn enforcement off (provider stays available)",
        )
        parser.add_argument(
            "--deactivate",
            action="store_true",
            help="Hide the provider from the login page",
        )
        parser.add_argument(
            "--activate",
            action="store_true",
            help="Show the provider on the login page again",
        )

    def handle(self, *args, **options):
        issuer = (options["issuer"] or "").strip().rstrip("/")
        # Validate before creating: a failed create must not leave
        # a half-configured provider row behind.
        existing = SsoProvider.objects.filter(issuer=issuer).first()
        if existing is None and not options["name"]:
            raise CommandError("--name is required when creating a provider")
        if existing is None and not options["client_id"]:
            raise CommandError("--client-id is required when creating a provider")
        # Enforcement is by email domain: resolve the effective
        # domain/enforcement (new flags win, otherwise keep what is
        # stored) before writing anything.
        domain = (
            options["domain"]
            if options["domain"] is not None
            else (existing.domain if existing else "")
        )
        enforce = existing.enforce_sso if existing else False
        if options["enforce"]:
            enforce = True
        if options["no_enforce"]:
            enforce = False
        if enforce and not (domain or "").strip():
            raise CommandError(
                "--enforce needs --domain: enforcement is by email domain"
            )
        provider, created = SsoProvider.objects.get_or_create(
            issuer=issuer, defaults={"name": "", "client_id": ""}
        )
        if options["name"]:
            provider.name = options["name"]
        if options["client_id"]:
            provider.client_id = options["client_id"]
        secret = options["client_secret"]
        if secret is None:
            secret = os.environ.get("SSO_CLIENT_SECRET", "")
        if options["clear_secret"]:
            provider.set_client_secret("")
        elif secret:
            provider.set_client_secret(secret)
        if options["domain"] is not None:
            provider.domain = options["domain"]
        if options["enforce"]:
            provider.enforce_sso = True
        if options["no_enforce"]:
            provider.enforce_sso = False
        if options["deactivate"]:
            provider.is_active = False
        if options["activate"]:
            provider.is_active = True
        provider.save()
        self.stdout.write(
            f"{'created' if created else 'updated'} provider "
            f"{provider.name} ({provider.id})\n"
            f"  issuer: {provider.issuer}\n"
            f"  domain: {provider.domain or '(none)'}\n"
            f"  enforce: {'yes' if provider.enforce_sso else 'no'}\n"
            f"  active: {'yes' if provider.is_active else 'no'}\n"
            "  Register this redirect URI at the provider:\n"
            "    <API base URL>/api/auth/sso/callback/"
        )
