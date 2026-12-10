"""Run the SignSeen MCP server on stdio (#278).

    python manage.py mcp_server [--api-key ss_...]

The key defaults to the SIGNSEEN_API_KEY environment variable. It
is verified before the loop starts, so a missing or invalid key
fails the command instead of starting a server that cannot do
anything. JSON-RPC runs on stdin/stdout; the ready banner goes to
stderr so stdout stays clean protocol.
"""

import os

from django.core.management.base import BaseCommand, CommandError

from apps.mcpserver.server import McpServer


class Command(BaseCommand):
    help = "Run the SignSeen MCP server on stdio (Model Context Protocol)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--api-key",
            default=None,
            help="API key for the account (defaults to SIGNSEEN_API_KEY).",
        )

    def handle(self, *args, **options):
        raw_key = options["api_key"] or os.environ.get("SIGNSEEN_API_KEY", "")
        if not raw_key:
            raise CommandError(
                "no API key: pass --api-key or set SIGNSEEN_API_KEY "
                "(create a key in the dashboard, API keys section)"
            )
        try:
            server = McpServer(raw_key)
        except ValueError as exc:
            raise CommandError(str(exc))
        server.serve()
