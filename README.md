# Allworkbot ⚡

A unified single-screen AI task automation platform built with **Streamlit**, **LangChain**, **Google Gemini (`langchain-google-genai`)**, **Composio**, and **SQLite**.

---

## 🎬 Demo

[![All-work-Bot demo](demo/allworkbot.gif)](demo/allworkbot.mp4)

[Watch the full video](demo/allworkbot.mp4) (39 seconds, no sound). AI replies and app data in the video are simulated.

Try the same demo without any API keys, after installing the requirements below:

```bash
python demo/demo_cli.py
```

---

## 🌟 Key Features

- **Single-Screen Interface with Dedicated Compartments:**
  - **💬 Task Agent**: Interactive chat, suggested task chips, live execution traces, and tool inspection.
  - **🔌 Integrations & Toolkits (DB Managed)**: Search across 1,500+ Composio accepted apps, enable/disable toggles stored in SQLite, and 1-click platform OAuth connections.
- **Search Any Composio App on Your Fingertips:** Real-time search across developer tools, communication, productivity, CRM, and media apps, plus custom toolkit slug registration.
- **SQLite Datastore:** Pure Python `sqlite3` tracking:
  - Enabled/disabled state per app
  - Connection status, credentials status, and OAuth redirect URLs
- **Session-only Chat Memory:** Conversation history and tool-call results stay in memory for the active chat and are discarded when you return to the menu or restart the app.
- **Per-session Tool Reuse:** Composio tools and the agent graph are loaded once and reused across turns in the active chat.
- **Live Tool Traces:** Real-time visual status indicators and collapsible execution inspect panels showing exactly what tools the agent called.

---

## 🧠 Composio Skill: one connection for every AI provider

Normally, every time you change your AI provider you have to connect all your apps again. The [`composio-connect`](skills/composio-connect/SKILL.md) skill removes that step. Your app logins stay in Composio, and any AI agent that supports skills can use them.

```
Claude Code ─┐
Codex ───────┤                                   ┌─ Gmail
Gemini CLI ──┼─► composio-connect ─► Composio ───┼─ Slack
Cursor ──────┤                                   ├─ GitHub
Allworkbot ──┘   (uses Composio directly)        └─ 1,500+ more
```

**1. Add the skill to your AI agent:**

```bash
npx skills add hetpatel733/All-work-Bot --skill composio-connect
```

Or copy the `skills/composio-connect` folder into your agent's skills folder: `.claude/skills/` for Claude Code, `.agents/skills/` for Codex, Gemini CLI and Cursor.

**2. Save your Composio key once** in `~/.composio-connect/.env`:

```bash
COMPOSIO_API_KEY=your_composio_api_key_here
COMPOSIO_USER_ID=your_user_identifier
```

Use the same `COMPOSIO_USER_ID` as in Allworkbot, and the apps you connected there work in your other agents too.

**3. Ask your agent**, for example: *"Connect my Notion"* or *"Create a GitHub issue for this bug"*. The agent finds the right tool, gives you a sign-in link if the app is not connected yet, and asks before it sends or changes anything.

When you switch to another AI provider, repeat step 1 there. Your apps are already connected.

The skill needs Python 3.9 or newer and no extra packages. It can also [set up the same connections over MCP](skills/composio-connect/references/mcp-clients.md).

---

## 🚀 Quickstart

### 1. Prerequisites
Ensure you have `uv` installed (or use the existing virtual environment):
```bash
# uv is installed
uv venv .venv --python 3.12
source .venv/bin/activate   # Windows: .venv\Scripts\activate
uv pip install -r requirements.txt
```

### 2. Configure Environment
Copy `.env.example` to `.env` and add your credentials:
```bash
GEMINI_API_KEY=your_gemini_api_key_here
GEMINI_MODEL=gemini-2.5-flash
COMPOSIO_API_KEY=your_composio_api_key_here
COMPOSIO_USER_ID=your_user_identifier
```

### 3. Launch the Terminal Application
Run the terminal-driven menu program:
```bash
python3 cli_app.py
# or using the virtual environment:
.venv/bin/python cli_app.py
```

---

## 🛠️ Project Structure

```
Allworkbot/
├── .venv/                 # Python 3.12 virtual environment
├── cli_app.py             # Menu-driven terminal application
├── agent.py               # LangChain + Gemini + Composio agent execution
├── composio_service.py    # Composio live toolkit discovery, OAuth & connections
├── db.py                  # Pure Python SQLite datastore
├── skills/
│   └── composio-connect/  # Skill that gives any AI agent your Composio apps
├── tests/                 # Skill tests, no API key needed
├── requirements.txt       # Project dependencies
├── .env.example           # Example environment variables
└── README.md              # Documentation
```

---

## 🔌 Connecting Apps via Composio

1. Open the left sidebar **Connected Apps** section.
2. Click **Connect** on any app (e.g. GitHub, Gmail, Slack).
3. Click the generated **Authorize** link to log in and approve permissions via OAuth.
4. Click **Check Connection Statuses** to confirm the active state.
5. In the chat input, instruct the agent to execute any task across your connected apps!
