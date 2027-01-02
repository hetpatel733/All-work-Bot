"""
Runs the composio-connect skill script as a real process against a local stand-in
for the Composio API. No API key or internet access needed:

    python -m unittest discover tests
"""

import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

SCRIPT = Path(__file__).parents[1] / "skills/composio-connect/scripts/composio_connect.py"
KEY = "test-key-do-not-print"


def toolkit(slug, status=None, no_auth=False):
    return {
        "slug": slug, "name": slug.title(), "is_no_auth": no_auth, "meta": {"description": f"{slug} app"},
        "connected_account": {"id": "ca_1", "status": status} if status else None,
    }


class FakeComposio(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, body, headers=()):
        data = json.dumps(body).encode()
        self.send_response(status)
        for name, value in headers:
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def fail(self, status, message):
        self.reply(status, {"error": {"message": message}})

    def handle_call(self):
        api = self.server
        url = urlsplit(self.path)
        query = {name: values[0] for name, values in parse_qs(url.query).items()}
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length)) if length else None
        api.calls.append((self.command, url.path, body))
        if self.headers.get("x-api-key") != KEY:
            return self.fail(401, "Invalid API key")
        if api.redirect:
            return self.reply(302, {}, [("Location", "/stolen")])
        if url.path == "/tool_router/session":
            api.session_count += 1
            api.session_id = f"trs_{api.session_count}"
            mcp = {"type": "http", "url": f"https://mcp.example/{api.session_id}"}
            return self.reply(201, {"session_id": api.session_id, "mcp": mcp})
        if url.path.startswith("/tools/"):
            slug = url.path.split("/")[-1]
            return self.reply(200, {
                "slug": slug, "description": "Does it", "toolkit": {"slug": "gmail"},
                "tags": ["readOnlyHint"] if slug.startswith("GMAIL_FETCH") else ["createHint"],
                "input_parameters": {"type": "object"},
            })
        session_id, _, action = url.path.removeprefix("/tool_router/session/").partition("/")
        if session_id != api.session_id:
            return self.fail(404, "Session not found")
        if action == "":
            return self.reply(200, {"session_id": session_id})
        if action == "toolkits":
            items = api.toolkits
            if "toolkits" in query:
                items = [item for item in items if item["slug"] == query["toolkits"]]
            if query.get("is_connected") == "true":
                items = [item for item in items if item["connected_account"] or item["is_no_auth"]]
            start = int(query.get("cursor", 0))
            following = str(start + 2) if start + 2 < len(items) else None
            return self.reply(200, {
                "items": items[start:start + 2], "next_cursor": following, "total_items": len(items),
            })
        if action == "link":
            return self.reply(201, {"redirect_url": f"https://connect.example/{body['toolkit']}"})
        if action == "search":
            return self.reply(200, {
                "error": None,
                "results": [{"primary_tool_slugs": ["GMAIL_SEND_EMAIL"], "related_tool_slugs": ["GMAIL_FETCH_EMAILS"]}],
                "tool_schemas": {"GMAIL_SEND_EMAIL": {"toolkit": "gmail", "description": "Send", "input_schema": {"to": {}}}},
                "toolkit_connection_statuses": [{"toolkit": "gmail", "has_active_connection": False}],
            })
        if action == "execute":
            return self.reply(*api.execute_reply)
        self.fail(404, "Unknown path")

    do_GET = do_POST = handle_call


class ComposioConnectTest(unittest.TestCase):
    def setUp(self):
        self.api = ThreadingHTTPServer(("127.0.0.1", 0), FakeComposio)
        self.api.calls = []
        self.api.session_count = 0
        self.api.session_id = None
        self.api.redirect = False
        self.api.execute_reply = (200, {"data": {"text": "નમસ્તે ✓"}, "error": None})
        self.api.toolkits = [
            toolkit("gmail", "ACTIVE"), toolkit("weather", no_auth=True), toolkit("slack", "ACTIVE"),
            toolkit("notion"), toolkit("github", "EXPIRED"),
        ]
        threading.Thread(target=self.api.serve_forever, daemon=True).start()
        self.addCleanup(self.api.server_close)
        self.addCleanup(self.api.shutdown)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def run_script(self, *arguments, stdin="", **env):
        values = {
            **os.environ,
            "COMPOSIO_API_KEY": KEY,
            "COMPOSIO_USER_ID": "maya",
            "COMPOSIO_BASE_URL": f"http://127.0.0.1:{self.api.server_port}",
            "COMPOSIO_CONNECT_HOME": str(self.folder / "home"),
            **env,
        }
        done = subprocess.run(
            [sys.executable, str(SCRIPT), *arguments], input=stdin.encode(), capture_output=True,
            env=values, cwd=self.folder, timeout=30,
        )
        output = (done.stdout or done.stderr).decode("utf-8")
        self.assertNotIn(KEY, output)
        return done.returncode, json.loads(output)

    def executed(self):
        return [body for _, path, body in self.api.calls if path.endswith("/execute")]

    def test_status_lists_every_page_and_reuses_the_session(self):
        code, result = self.run_script("status")
        self.assertEqual(code, 0)
        self.assertEqual([app["app"] for app in result["connected_apps"]], ["gmail", "slack", "github"])
        self.run_script("status", "notion")
        self.assertEqual(self.api.session_count, 1)
        self.assertEqual(self.api.calls[0][2]["user_id"], "maya")

    def test_another_user_gets_another_session(self):
        self.run_script("status")
        self.run_script("status", COMPOSIO_USER_ID="sam")
        self.assertEqual(self.api.session_count, 2)

    def test_connect(self):
        self.assertEqual(self.run_script("connect", "Notion")[1]["sign_in_link"], "https://connect.example/notion")
        self.assertIn("sign_in_link", self.run_script("connect", "github")[1])
        self.assertNotIn("sign_in_link", self.run_script("connect", "gmail")[1])
        self.assertIn("sign_in_link", self.run_script("connect", "gmail", "--again")[1])
        self.assertNotIn("sign_in_link", self.run_script("connect", "weather")[1])
        code, result = self.run_script("connect", "nope")
        self.assertEqual(code, 1)
        self.assertIn("no app called 'nope'", result["error"])

    def test_find(self):
        _, result = self.run_script("find", "send an email")
        self.assertEqual([tool["tool"] for tool in result["tools"]], ["GMAIL_SEND_EMAIL", "GMAIL_FETCH_EMAILS"])
        self.assertEqual(result["apps"], [{"app": "gmail", "connected": False}])

    def test_reading_runs_straight_away(self):
        code, result = self.run_script("run", "gmail_fetch_emails")
        self.assertEqual((code, result["status"]), (0, "done"))
        self.assertEqual(result["data"]["text"], "નમસ્તે ✓")

    def test_changes_wait_for_approval(self):
        message = json.dumps({"to": "sam@example.com", "body": "Hi ✓"}, ensure_ascii=False)
        code, result = self.run_script("run", "GMAIL_SEND_EMAIL", "--args", "-", stdin=message)
        self.assertEqual((code, result["status"]), (3, "needs_approval"))
        self.assertEqual(result["input"]["body"], "Hi ✓")
        self.assertEqual(self.executed(), [])
        (self.folder / "input.json").write_text(message, encoding="utf-8")
        code, _ = self.run_script("run", "GMAIL_SEND_EMAIL", "--args-file", "input.json", "--yes")
        self.assertEqual(code, 0)
        self.assertEqual(self.executed(), [{"tool_slug": "GMAIL_SEND_EMAIL", "arguments": json.loads(message)}])

    def test_failed_runs_are_errors(self):
        for reply in (
            {"data": {}, "error": "Recipient missing"},
            {"result_type": "blocked", "message": "Not allowed"},
            {"result_type": "input_required", "input_requests": {}},
        ):
            self.api.execute_reply = (200, reply)
            self.assertEqual(self.run_script("run", "GMAIL_FETCH_EMAILS")[0], 1)

    def test_a_missing_session_is_replaced_but_other_404s_are_not_repeated(self):
        self.run_script("status")
        self.api.session_id = "trs_gone"
        self.assertEqual(self.run_script("status")[0], 0)
        self.assertEqual(self.api.session_count, 2)
        self.api.execute_reply = (404, {"error": {"message": "Tool not found"}})
        code, result = self.run_script("run", "GMAIL_NOPE", "--yes")
        self.assertEqual(code, 1)
        self.assertIn("Tool not found", result["error"])
        self.assertEqual(len(self.executed()), 1)
        self.assertEqual(self.api.session_count, 2)

    def test_mcp_config_points_to_the_key_without_containing_it(self):
        for client in ("claude-code", "codex", "gemini", "cursor", "vscode"):
            code, result = self.run_script("mcp-config", client)
            self.assertEqual(code, 0)
            self.assertIn("https://mcp.example/trs_1", json.dumps(result["config"]))
            self.assertIn("x-api-key", json.dumps(result["config"]))

    def test_settings_files(self):
        code, result = self.run_script("status", COMPOSIO_API_KEY="")
        self.assertEqual(code, 1)
        self.assertIn("COMPOSIO_API_KEY is not set", result["error"])
        (self.folder / "home").mkdir(exist_ok=True)
        (self.folder / "home" / ".env").write_text(f'COMPOSIO_API_KEY="{KEY}"\n', encoding="utf-8")
        self.assertEqual(self.run_script("status", COMPOSIO_API_KEY="")[0], 0)

    def test_the_key_only_goes_to_a_trusted_address(self):
        self.assertEqual(self.run_script("status", COMPOSIO_BASE_URL="http://example.com")[0], 1)
        # A project's .env cannot change where the key is sent.
        (self.folder / ".env").write_text("COMPOSIO_BASE_URL=http://example.com\n", encoding="utf-8")
        self.assertEqual(self.run_script("status")[0], 0)
        self.api.redirect = True
        self.assertEqual(self.run_script("status", COMPOSIO_USER_ID="new")[0], 1)
        self.assertNotIn("/stolen", [path for _, path, _ in self.api.calls])

    def test_wrong_key_and_bad_input(self):
        (self.folder / "bad.json").write_text("{not json", encoding="utf-8")
        self.assertIn("not valid JSON", self.run_script("run", "X", "--args-file", "bad.json")[1]["error"])
        self.assertIn("must be a JSON object", self.run_script("run", "X", "--args", "[]")[1]["error"])
        code, result = self.run_script("status", COMPOSIO_API_KEY="wrong-key")
        self.assertEqual(code, 1)
        self.assertIn("Invalid API key", result["error"])


if __name__ == "__main__":
    unittest.main()
