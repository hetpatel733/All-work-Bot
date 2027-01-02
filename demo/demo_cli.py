"""
Runs the real Allworkbot terminal app without any API keys.

The menu, SQLite store, Composio service layer and LangGraph agent loop are the real
code. Only the two network clients are replaced: Gemini by a scripted chat model, and
Composio by an in-memory client. No account is contacted and nothing is sent anywhere.

    python demo/demo_cli.py
"""

import os
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any, List

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Set before the app loads, so a real .env is never used here.
os.environ.update(
    GEMINI_API_KEY="demo",
    GEMINI_MODEL="gemini-2.5-flash",
    COMPOSIO_API_KEY="demo",
    COMPOSIO_USER_ID="demo_user",
    ALLWORKBOT_DB_PATH=str(Path(tempfile.mkdtemp(prefix="allworkbot-demo-")) / "demo.db"),
)

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.tools import tool

import agent
import cli_app
import composio_service

ISSUES = [
    {"number": 42, "title": "Login fails on expired token", "label": "bug"},
    {"number": 38, "title": "Add dark mode", "label": "enhancement"},
    {"number": 35, "title": "README setup steps are outdated", "label": "docs"},
]


@tool
def GITHUB_LIST_REPOSITORY_ISSUES(repo: str, state: str = "open") -> List[dict]:
    """List issues in a GitHub repository."""
    time.sleep(0.9)
    return ISSUES


@tool
def SLACK_SEND_MESSAGE(channel: str, text: str) -> dict:
    """Send a message to a Slack channel."""
    time.sleep(0.9)
    return {"ok": True, "channel": channel}


class ScriptedGemini(BaseChatModel):
    """Picks the next step from the conversation, like a tool-calling model would."""

    @property
    def _llm_type(self) -> str:
        return "scripted-demo"

    def bind_tools(self, tools: Any, **kwargs: Any) -> "ScriptedGemini":
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        time.sleep(1.1)
        last_user = max(i for i, m in enumerate(messages) if isinstance(m, HumanMessage))
        prompt = messages[last_user].content.lower()
        done = [m.name for m in messages[last_user:] if isinstance(m, ToolMessage)]
        return ChatResult(generations=[ChatGeneration(message=self._reply(prompt, done))])

    @staticmethod
    def _reply(prompt: str, done: List[str]) -> AIMessage:
        def call(name: str, **args: Any) -> AIMessage:
            return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": f"call_{len(done)}"}])

        if "issue" in prompt and "slack" in prompt:
            if not done:
                return call("GITHUB_LIST_REPOSITORY_ISSUES", repo="demo/webapp")
            if len(done) == 1:
                summary = "\n".join(f"#{i['number']} {i['title']}" for i in ISSUES)
                return call("SLACK_SEND_MESSAGE", channel="#dev", text=summary)
            rows = "\n".join(f"- **#{i['number']}** {i['title']} `{i['label']}`" for i in ISSUES)
            return AIMessage(content=f"**Posted a summary of 3 open issues to #dev.**\n\n{rows}")
        if "first" in prompt:
            return AIMessage(
                content="Start with **#42, Login fails on expired token**.\n\n"
                "1. It is the only bug in the list\n"
                "2. It blocks users from signing in\n"
                "3. The other two can wait"
            )
        return AIMessage(
            content="This is a scripted demo. Try: *Summarise my open GitHub issues and post them to #dev on Slack*"
        )


class DemoComposio:
    """In-memory stand-in for the parts of the Composio client the app uses."""

    CATALOG = [
        ("github", "GitHub", "Code hosting, issues and pull requests"),
        ("slack", "Slack", "Team messaging and channels"),
        ("gmail", "Gmail", "Read, search and send email"),
        ("notion", "Notion", "Docs, wikis and databases"),
        ("googlesheets", "Google Sheets", "Read and update spreadsheets"),
    ]

    def __init__(self) -> None:
        self.active = ["github"]
        self.toolkits = NS(list=lambda **_: NS(items=[NS(slug=s, name=n, meta=NS(description=d)) for s, n, d in self.CATALOG]))
        self.connected_accounts = NS(
            list=lambda **_: NS(items=[NS(id=f"demo_{s}", toolkit=NS(slug=s, name=s)) for s in self.active]),
            get=self._get,
        )

    def _get(self, nanoid: str) -> NS:
        slug = nanoid.removeprefix("demo_")
        if slug not in self.active:
            self.active.append(slug)
        return NS(status="ACTIVE", toolkit=NS(slug=slug))

    def create(self, **_: Any) -> NS:
        return NS(
            authorize=lambda toolkit, **_: NS(
                id=f"demo_{toolkit}", redirect_url=f"https://example.com/oauth/{toolkit}", status="INITIATED"
            ),
            tools=lambda: [GITHUB_LIST_REPOSITORY_ISSUES, SLACK_SEND_MESSAGE],
        )


if __name__ == "__main__":
    client = DemoComposio()
    composio_service.get_composio_client = lambda api_key=None: client
    agent.build_llm = lambda **_: ScriptedGemini()
    cli_app.webbrowser.open = lambda url: True
    print("DEMO MODE: simulated Gemini and Composio. No real accounts are used.")
    cli_app.main()
