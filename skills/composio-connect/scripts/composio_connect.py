#!/usr/bin/env python3
"""
Connect and use any app through Composio, from any AI agent.

Uses only the Python standard library, so the skill folder can be copied to any
agent without installing packages. Connections belong to COMPOSIO_USER_ID in the
user's Composio project, not to the AI provider that runs this script.
"""

import argparse
import hashlib
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

DEFAULT_BASE_URL = "https://backend.composio.dev/api/v3.1"
SETTING_NAMES = ("COMPOSIO_API_KEY", "COMPOSIO_USER_ID")
MCP_CLIENTS = ("claude-code", "codex", "gemini", "cursor", "vscode")
NEEDS_APPROVAL = 3


class ComposioError(Exception):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse redirects, because urllib would send the API key to the new host."""

    def redirect_request(self, *args, **kwargs):
        return None


def home_dir():
    return Path(os.getenv("COMPOSIO_CONNECT_HOME") or Path.home() / ".composio-connect")


def read_env_file(path):
    values = {}
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError:
        return values
    for line in text.splitlines():
        name, separator, value = line.strip().partition("=")
        name = name.replace("export ", "", 1).strip()
        if separator and name in SETTING_NAMES:
            values[name] = value.strip().strip("\"'")
    return values


def load_settings():
    """Read the key and user ID: environment first, then ./.env, then the home folder."""
    settings = {}
    for source in (os.environ, read_env_file(Path(".env")), read_env_file(home_dir() / ".env")):
        for name in SETTING_NAMES:
            if not settings.get(name) and source.get(name, "").strip():
                settings[name] = source[name].strip()
    if not settings.get("COMPOSIO_API_KEY"):
        raise ComposioError(
            "COMPOSIO_API_KEY is not set. Get a key at https://platform.composio.dev and save it "
            f"in the environment or in {home_dir() / '.env'}."
        )
    return settings["COMPOSIO_API_KEY"], settings.get("COMPOSIO_USER_ID", "default_user")


class Composio:
    def __init__(self, api_key, user_id):
        self.api_key = api_key
        self.user_id = user_id
        # Read from the real environment only: a project's .env must not be able
        # to send the key to another server.
        self.base_url = os.getenv("COMPOSIO_BASE_URL", DEFAULT_BASE_URL).rstrip("/")
        url = urllib.parse.urlsplit(self.base_url)
        if url.scheme != "https" and url.hostname not in ("localhost", "127.0.0.1"):
            raise ComposioError("COMPOSIO_BASE_URL must use https.")
        self.opener = urllib.request.build_opener(NoRedirect)
        self.state_path = home_dir() / "sessions.json"
        owner = "\n".join((self.base_url, api_key, user_id))
        self.state_key = hashlib.sha256(owner.encode()).hexdigest()

    def request(self, method, path, body=None, query=None):
        url = self.base_url + path
        if query:
            url += "?" + urllib.parse.urlencode(query)
        request = urllib.request.Request(
            url,
            method=method,
            data=None if body is None else json.dumps(body).encode(),
            headers={
                "x-api-key": self.api_key,
                "Content-Type": "application/json",
                "User-Agent": "composio-connect-skill",
            },
        )
        try:
            with self.opener.open(request, timeout=120) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            raise ComposioError(describe_http_error(error), error.code) from None
        except ValueError:
            raise ComposioError("Composio returned a reply that is not valid JSON.") from None
        except OSError as error:
            reason = getattr(error, "reason", None) or error
            raise ComposioError(
                f"No reply from Composio ({reason}). If this was a change, check in the app "
                "whether it went through before trying again."
            ) from None

    def read_sessions(self):
        try:
            sessions = json.loads(self.state_path.read_text(encoding="utf-8"))
            return sessions if isinstance(sessions, dict) else {}
        except (OSError, ValueError):
            return {}

    def session(self, renew=False):
        """Return the saved session for this user, creating one when needed."""
        sessions = self.read_sessions()
        saved = sessions.get(self.state_key)
        if saved and not renew:
            return saved
        created = self.request(
            "POST",
            "/tool_router/session",
            {"user_id": self.user_id, "manage_connections": {"enable": True}},
        )
        saved = {"session_id": created["session_id"], "mcp_url": created["mcp"]["url"]}
        sessions[self.state_key] = saved
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            self.state_path.write_text(json.dumps(sessions, indent=2), encoding="utf-8")
        except OSError:
            pass  # Saving only avoids creating a new session next time.
        return saved

    def in_session(self, method, action, body=None, query=None):
        def call(session):
            session_id = urllib.parse.quote(session["session_id"], safe="")
            return self.request(method, f"/tool_router/session/{session_id}/{action}", body, query)

        session = self.session()
        try:
            return call(session)
        except ComposioError as error:
            if error.status != 404:
                raise
            # A 404 is also how an unknown app or tool is reported. Only replace
            # the session, and repeat the call, when the session itself is gone.
            if self.session_exists(session):
                raise
        return call(self.session(renew=True))

    def session_exists(self, session):
        session_id = urllib.parse.quote(session["session_id"], safe="")
        try:
            self.request("GET", f"/tool_router/session/{session_id}")
            return True
        except ComposioError as error:
            if error.status == 404:
                return False
            raise

    def toolkits(self, **query):
        items, cursor = [], None
        while True:
            page_query = {"limit": 50, **query, **({"cursor": cursor} if cursor else {})}
            page = self.in_session("GET", "toolkits", query=page_query)
            items += page["items"]
            cursor = page.get("next_cursor")
            if not cursor:
                return items

    def toolkit(self, slug):
        for item in self.toolkits(toolkits=slug):
            if item["slug"].lower() == slug:
                return item
        raise ComposioError(f"Composio has no app called '{slug}'. Search with: apps {slug}")

    def tool(self, slug):
        return self.request("GET", f"/tools/{urllib.parse.quote(slug, safe='')}")


def describe_http_error(error):
    try:
        details = json.loads(error.read().decode("utf-8"))["error"]
        parts = [details.get("message"), details.get("suggested_fix")]
        message = " ".join(part for part in parts if part)
    except (ValueError, KeyError, TypeError, AttributeError, OSError):
        message = ""
    return f"Composio error {error.code}: {message or error.reason}"


def connection_state(item):
    if item.get("is_no_auth"):
        return "NO_SIGN_IN_NEEDED"
    return (item.get("connected_account") or {}).get("status") or "NOT_CONNECTED"


def summarize_app(item):
    return {"app": item["slug"], "name": item["name"], "connection": connection_state(item)}


def command_status(client, options):
    if options.app:
        return summarize_app(client.toolkit(options.app.lower()))
    apps = [summarize_app(item) for item in client.toolkits(is_connected="true")]
    # Apps without sign-in count as connected in Composio, but the user never connected them.
    apps = [app for app in apps if app["connection"] != "NO_SIGN_IN_NEEDED"]
    return {"user_id": client.user_id, "connected_apps": apps}


def command_apps(client, options):
    query = {"limit": options.limit}
    if options.words:
        query["search"] = " ".join(options.words)
    page = client.in_session("GET", "toolkits", query=query)
    apps = [
        {**summarize_app(item), "description": (item.get("meta") or {}).get("description", "")}
        for item in page["items"]
    ]
    return {"total": page.get("total_items"), "apps": apps}


def command_connect(client, options):
    app = options.app.lower()
    current = summarize_app(client.toolkit(app))
    if current["connection"] == "NO_SIGN_IN_NEEDED":
        return {**current, "next_step": "This app is ready to use."}
    if current["connection"] == "ACTIVE" and not options.again:
        return {**current, "next_step": "Already connected. Use --again to add another account."}
    link = client.in_session("POST", "link", {"toolkit": app})
    return {
        "app": app,
        "connection": "WAITING_FOR_USER",
        "sign_in_link": link["redirect_url"],
        "next_step": f"Ask the user to open the link and approve access, then run: status {app}",
    }


def command_find(client, options):
    found = client.in_session("POST", "search", {"queries": [{"use_case": options.task}]})
    if found.get("error") and not found.get("results"):
        raise ComposioError(f"Search failed: {found['error']}")
    schemas = found.get("tool_schemas") or {}
    slugs = []
    guidance = []
    for result in found.get("results") or []:
        slugs += (result.get("primary_tool_slugs") or []) + (result.get("related_tool_slugs") or [])
        guidance += [result["execution_guidance"]] if result.get("execution_guidance") else []
        guidance += result.get("known_pitfalls") or []
    tools = []
    for slug in dict.fromkeys(slugs):
        schema = schemas.get(slug) or {}
        tools.append({
            "tool": slug,
            "app": schema.get("toolkit"),
            "description": schema.get("description"),
            "input": schema.get("input_schema"),
        })
    return {
        "tools": tools,
        "apps": [
            {"app": status["toolkit"], "connected": status["has_active_connection"]}
            for status in found.get("toolkit_connection_statuses") or []
        ],
        "guidance": guidance,
    }


def command_schema(client, options):
    tool = client.tool(options.tool.upper())
    return {
        "tool": tool["slug"],
        "app": tool["toolkit"]["slug"],
        "description": tool["description"],
        "read_only": "readOnlyHint" in (tool.get("tags") or []),
        "input": tool["input_parameters"],
    }


def read_arguments(options):
    try:
        if options.args_file:
            text = Path(options.args_file).read_text(encoding="utf-8-sig")
        elif options.args == "-":
            text = sys.stdin.buffer.read().decode("utf-8-sig")
        else:
            text = options.args
        arguments = json.loads(text)
    except OSError as error:
        raise ComposioError(f"Cannot read the input file: {error}") from None
    except ValueError as error:
        raise ComposioError(f"The tool input is not valid JSON: {error}") from None
    if not isinstance(arguments, dict):
        raise ComposioError("The tool input must be a JSON object.")
    return arguments


def command_run(client, options):
    slug = options.tool.upper()
    arguments = read_arguments(options)
    if not options.yes:
        tool = client.tool(slug)
        # Tools without a hint are treated as changes.
        if "readOnlyHint" not in (tool.get("tags") or []):
            return {
                "status": "needs_approval",
                "tool": slug,
                "app": tool["toolkit"]["slug"],
                "action": tool["description"],
                "input": arguments,
                "next_step": "Nothing was run. Show this to the user. After a clear yes, repeat with --yes.",
            }
    result = client.in_session("POST", "execute", {"tool_slug": slug, "arguments": arguments})
    kind = result.get("result_type")
    if kind == "blocked":
        raise ComposioError(f"{slug} was blocked by a Composio rule: {result.get('message')}")
    if kind == "input_required":
        raise ComposioError(f"{slug} did not run: the Composio project asks for its own approval first.")
    if result.get("error") or kind == "failed":
        raise ComposioError(f"{slug} failed: {result.get('error') or 'no reason given'}")
    return {"status": "done", "tool": slug, "data": result.get("data")}


def command_mcp_config(client, options):
    url = client.session()["mcp_url"]
    if options.client == "codex":
        # A JSON string is also a valid TOML string.
        config = (
            "[mcp_servers.composio]\n"
            f"url = {json.dumps(url)}\n"
            'env_http_headers = { "x-api-key" = "COMPOSIO_API_KEY" }\n'
        )
        return {"file": "~/.codex/config.toml", "config": config}
    if options.client == "vscode":
        return {
            "file": ".vscode/mcp.json",
            "config": {
                "inputs": [{
                    "type": "promptString",
                    "id": "composio-api-key",
                    "description": "Composio API key",
                    "password": True,
                }],
                "servers": {"composio": {
                    "type": "http",
                    "url": url,
                    "headers": {"x-api-key": "${input:composio-api-key}"},
                }},
            },
        }
    file, server = {
        "claude-code": (".mcp.json", {
            "type": "http", "url": url, "headers": {"x-api-key": "${COMPOSIO_API_KEY}"},
        }),
        "gemini": ("~/.gemini/settings.json", {
            "httpUrl": url, "headers": {"x-api-key": "$COMPOSIO_API_KEY"},
        }),
        "cursor": ("~/.cursor/mcp.json", {
            "url": url, "headers": {"x-api-key": "${env:COMPOSIO_API_KEY}"},
        }),
    }[options.client]
    return {"file": file, "config": {"mcpServers": {"composio": server}}}


def build_parser():
    parser = argparse.ArgumentParser(description="Connect and use any app through Composio.")
    commands = parser.add_subparsers(dest="command", required=True)

    status = commands.add_parser("status", help="list connected apps, or check one app")
    status.add_argument("app", nargs="?")
    status.set_defaults(handler=command_status)

    apps = commands.add_parser("apps", help="search the apps Composio supports")
    apps.add_argument("words", nargs="*")
    apps.add_argument("--limit", type=int, choices=range(1, 51), default=15, metavar="1-50")
    apps.set_defaults(handler=command_apps)

    connect = commands.add_parser("connect", help="create a sign-in link for an app")
    connect.add_argument("app")
    connect.add_argument("--again", action="store_true", help="connect another account")
    connect.set_defaults(handler=command_connect)

    find = commands.add_parser("find", help="find the right tools for a task")
    find.add_argument("task")
    find.set_defaults(handler=command_find)

    schema = commands.add_parser("schema", help="show a tool's input fields")
    schema.add_argument("tool")
    schema.set_defaults(handler=command_schema)

    run = commands.add_parser("run", help="run a tool")
    run.add_argument("tool")
    source = run.add_mutually_exclusive_group()
    source.add_argument("--args", default="{}", help="input as JSON, or - to read it from stdin")
    source.add_argument("--args-file", help="file with the input as JSON")
    run.add_argument("--yes", action="store_true", help="the user approved this exact action")
    run.set_defaults(handler=command_run)

    mcp = commands.add_parser("mcp-config", help="print MCP settings for another AI client")
    mcp.add_argument("client", choices=MCP_CLIENTS)
    mcp.set_defaults(handler=command_mcp_config)
    return parser


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    options = build_parser().parse_args(argv)
    try:
        result = options.handler(Composio(*load_settings()), options)
    except ComposioError as error:
        print(json.dumps({"error": str(error)}, indent=2, ensure_ascii=False), file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return NEEDS_APPROVAL if result.get("status") == "needs_approval" else 0


if __name__ == "__main__":
    sys.exit(main())
