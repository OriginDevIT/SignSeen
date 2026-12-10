"""JSON-RPC 2.0 / MCP server over stdio (#278).

The transport is newline-delimited JSON-RPC on stdin/stdout, the
Model Context Protocol's stdio transport: one JSON object per line,
no extra output on stdout (logs go to stderr). The server speaks
the initialize / ping / tools/list / tools/call methods; anything
else answers -32601, malformed input answers -32700 / -32600.

Authentication is the account's API key, presented once at startup
(--api-key or SIGNSEEN_API_KEY): the key is verified against the
stored hash before the loop starts, so a bad key fails fast instead
of failing the first tool call. Every tool call then re-presents
that key to the public API, so per-key rate limits still apply.

No new dependency: the protocol is plain JSON-RPC, implemented
here on the standard library.
"""

import json
import sys

from apps.accounts.models import ApiKey

from .tools import call_tool, tool_definitions

SERVER_NAME = "signseen"
SERVER_VERSION = "0.1.0"

# Protocol versions this server answers; a client asking for one
# of these gets it echoed, anything else gets the latest.
SUPPORTED_PROTOCOL_VERSIONS = ("2024-11-05", "2025-03-26", "2025-06-18")
LATEST_PROTOCOL_VERSION = "2025-06-18"

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602


class McpServer:
    def __init__(self, api_key: str):
        """Verify the API key now: an unknown, revoked, or wrong key
        raises ValueError instead of starting a server that cannot
        do anything."""
        key = ApiKey.authenticate(api_key) if api_key else None
        if key is None:
            raise ValueError(
                "invalid API key - create one in the dashboard "
                "(API keys section) and pass it as --api-key or "
                "SIGNSEEN_API_KEY"
            )
        self.api_key = api_key
        self.account = key.account

    # -- JSON-RPC plumbing -------------------------------------------------

    def handle_message(self, message):
        """One decoded JSON-RPC message -> a response dict, or None
        for a notification (no reply)."""
        if not isinstance(message, dict):
            return self._error(None, INVALID_REQUEST, "request must be an object")
        method = message.get("method")
        if not isinstance(method, str) or not method:
            return self._error(
                message.get("id"), INVALID_REQUEST, "request needs a method"
            )
        request_id = message.get("id")
        if method.startswith("notifications/"):
            return None
        handler = {
            "initialize": self._initialize,
            "ping": self._ping,
            "tools/list": self._tools_list,
            "tools/call": self._tools_call,
        }.get(method)
        if handler is None:
            return self._error(request_id, METHOD_NOT_FOUND, f"unknown method: {method}")
        params = message.get("params")
        if params is None:
            params = {}
        if not isinstance(params, dict):
            return self._error(request_id, INVALID_PARAMS, "params must be an object")
        try:
            result = handler(params)
        except Exception as exc:  # a handler bug is still a JSON-RPC reply
            print(f"mcp: handler for {method} failed: {exc!r}", file=sys.stderr)
            return self._error(request_id, INVALID_PARAMS, f"the {method} call failed")
        if request_id is None:
            return None
        return {"jsonrpc": "2.0", "id": request_id, "result": result}

    @staticmethod
    def _error(request_id, code, message):
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "error": {"code": code, "message": message},
        }

    # -- MCP methods -------------------------------------------------------

    def _initialize(self, params):
        requested = params.get("protocolVersion")
        version = (
            requested
            if requested in SUPPORTED_PROTOCOL_VERSIONS
            else LATEST_PROTOCOL_VERSION
        )
        return {
            "protocolVersion": version,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
        }

    @staticmethod
    def _ping(_params):
        return {}

    @staticmethod
    def _tools_list(_params):
        return {"tools": tool_definitions()}

    def _tools_call(self, params):
        name = params.get("name")
        if not isinstance(name, str) or not name:
            raise ValueError("tools/call needs a tool name")
        arguments = params.get("arguments") or {}
        if not isinstance(arguments, dict):
            raise ValueError("tools/call arguments must be an object")
        return call_tool(self, name, arguments)

    # -- stdio loop --------------------------------------------------------

    def serve(self, instream=None, outstream=None):
        """Read JSON-RPC lines from stdin, write replies to stdout.
        A blank line is skipped; a line that is not JSON gets a
        -32700 reply; EOF ends the server."""
        instream = instream if instream is not None else sys.stdin
        outstream = outstream if outstream is not None else sys.stdout
        print(
            f"SignSeen MCP server ready (account {self.account.email})",
            file=sys.stderr,
        )
        for line in instream:
            line = line.strip()
            if not line:
                continue
            try:
                message = json.loads(line)
            except ValueError:
                response = self._error(None, PARSE_ERROR, "not valid JSON")
                outstream.write(json.dumps(response) + "\n")
                outstream.flush()
                continue
            response = self.handle_message(message)
            if response is not None:
                outstream.write(json.dumps(response) + "\n")
                outstream.flush()
