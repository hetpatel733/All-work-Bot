"""
Composio Service for Allworkbot.
Provides authentication links, toolkit connection management, dynamic search across
1,500+ Composio accepted apps, and tool retrieval for LangChain.
"""

import os
from typing import Any, Dict, List, Optional
from composio import Composio
from composio_langchain import LangchainProvider

import db

# Built-in rich catalog covering popular platforms across categories
BUILTIN_TOOLKITS = [
    # Developer & Code
    {"slug": "github", "name": "GitHub", "icon": "🐙", "category": "Developer", "description": "Manage repositories, issues, PRs, and commits"},
    {"slug": "gitlab", "name": "GitLab", "icon": "🦊", "category": "Developer", "description": "GitLab projects, pipelines, and merge requests"},
    {"slug": "linear", "name": "Linear", "icon": "📐", "category": "Developer", "description": "Streamlined issue and project tracking"},
    {"slug": "jira", "name": "Jira", "icon": "🔷", "category": "Developer", "description": "Agile project and sprint issue tracking"},
    {"slug": "clickup", "name": "ClickUp", "icon": "🎯", "category": "Developer", "description": "All-in-one project management and tasks"},
    {"slug": "sentry", "name": "Sentry", "icon": "🚨", "category": "Developer", "description": "Application error tracking and performance monitoring"},
    {"slug": "supabase", "name": "Supabase", "icon": "⚡", "category": "Developer", "description": "PostgreSQL database and backend services"},
    {"slug": "hackernews", "name": "Hacker News", "icon": "📰", "category": "Developer", "description": "Browse top tech stories and comments (No auth)", "no_auth": True},

    # Communication & Social
    {"slug": "gmail", "name": "Gmail", "icon": "✉️", "category": "Communication", "description": "Read, search, draft, and send emails"},
    {"slug": "slack", "name": "Slack", "icon": "💬", "category": "Communication", "description": "Send channel messages, DMs, and inspect chats"},
    {"slug": "discord", "name": "Discord", "icon": "🎮", "category": "Communication", "description": "Discord server bot actions, channels, and messages"},
    {"slug": "telegram", "name": "Telegram", "icon": "✈️", "category": "Communication", "description": "Telegram bot messaging and channel updates"},
    {"slug": "whatsapp", "name": "WhatsApp", "icon": "📱", "category": "Communication", "description": "WhatsApp business notifications and messaging"},
    {"slug": "twitter", "name": "Twitter / X", "icon": "🐦", "category": "Communication", "description": "Post tweets, search mentions, and read profiles"},
    {"slug": "zoom", "name": "Zoom", "icon": "📹", "category": "Communication", "description": "Schedule video meetings and manage recordings"},
    {"slug": "microsoft_teams", "name": "Microsoft Teams", "icon": "👥", "category": "Communication", "description": "Teams channels, chats, and meetings"},

    # Productivity & Knowledge
    {"slug": "notion", "name": "Notion", "icon": "📝", "category": "Productivity", "description": "Create and search Notion pages, databases, and blocks"},
    {"slug": "googlecalendar", "name": "Google Calendar", "icon": "📅", "category": "Productivity", "description": "View, schedule, and update calendar events"},
    {"slug": "googlesheets", "name": "Google Sheets", "icon": "📊", "category": "Productivity", "description": "Read, append, and update spreadsheet rows"},
    {"slug": "googledrive", "name": "Google Drive", "icon": "📁", "category": "Productivity", "description": "Search, upload, and organize cloud files"},
    {"slug": "trello", "name": "Trello", "icon": "📋", "category": "Productivity", "description": "Manage boards, cards, and task lists"},
    {"slug": "asana", "name": "Asana", "icon": "🏵️", "category": "Productivity", "description": "Team task tracking and workflow automation"},
    {"slug": "todoist", "name": "Todoist", "icon": "✅", "category": "Productivity", "description": "Personal task lists, priorities, and deadlines"},
    {"slug": "airtable", "name": "Airtable", "icon": "🧩", "category": "Productivity", "description": "Relational databases and custom workflows"},

    # CRM, Sales & Finance
    {"slug": "hubspot", "name": "HubSpot", "icon": "🟠", "category": "CRM & Sales", "description": "Manage contacts, deals, and sales pipelines"},
    {"slug": "salesforce", "name": "Salesforce", "icon": "☁️", "category": "CRM & Sales", "description": "Enterprise customer relationships and leads"},
    {"slug": "stripe", "name": "Stripe", "icon": "💳", "category": "CRM & Sales", "description": "Manage payments, invoices, and subscriptions"},
    {"slug": "zendesk", "name": "Zendesk", "icon": "🎧", "category": "CRM & Sales", "description": "Customer support tickets and knowledge base"},
    {"slug": "pipedrive", "name": "Pipedrive", "icon": "🟢", "category": "CRM & Sales", "description": "Activity-based sales CRM and deals"},

    # Media, Utilities & Tools
    {"slug": "weather", "name": "Weather", "icon": "☀️", "category": "Utilities", "description": "Current weather reports and forecasts (No auth)", "no_auth": True},
    {"slug": "spotify", "name": "Spotify", "icon": "🎵", "category": "Utilities", "description": "Control playback, browse playlists, and search tracks"},
    {"slug": "youtube", "name": "YouTube", "icon": "▶️", "category": "Utilities", "description": "Search videos, channels, and playlists"},
    {"slug": "reddit", "name": "Reddit", "icon": "🤖", "category": "Utilities", "description": "Browse subreddits, posts, and user submissions"},
]

DEFAULT_TOOLKITS = BUILTIN_TOOLKITS


def init_toolkits_catalog(api_key: Optional[str] = None) -> None:
    """
    Populate SQLite database with the toolkit catalog.
    If Composio API key is provided, syncs live toolkits from Composio Platform.
    """
    existing = db.get_stored_toolkits()
    if not existing:
        db.bulk_upsert_toolkits_metadata(BUILTIN_TOOLKITS)

    client = get_composio_client(api_key)
    if client:
        try:
            live_toolkits = client.toolkits.list(limit=250)
            items_to_cache = []
            for item in live_toolkits.items:
                slug = item.slug
                name = item.name
                desc = item.meta.description if item.meta and item.meta.description else ""
                logo = item.meta.logo if item.meta else None
                cats = item.meta.categories if item.meta and item.meta.categories else ["General"]
                cat = cats[0] if isinstance(cats, list) and len(cats) > 0 else "General"
                no_auth = getattr(item, "no_auth", False)

                items_to_cache.append({
                    "slug": slug,
                    "name": name,
                    "icon": "⚡",
                    "logo": logo,
                    "category": cat.capitalize() if isinstance(cat, str) else "General",
                    "description": desc,
                    "no_auth": bool(no_auth),
                })
            if items_to_cache:
                db.bulk_upsert_toolkits_metadata(items_to_cache)
        except Exception as e:
            print(f"Notice: live Composio catalog sync skipped ({e}). Using local catalog.")


def get_composio_client(api_key: Optional[str] = None) -> Optional[Composio]:
    """Initialize Composio client with LangchainProvider."""
    key = api_key or os.getenv("COMPOSIO_API_KEY")
    if not key:
        return None
    try:
        return Composio(api_key=key, provider=LangchainProvider())
    except Exception as e:
        print(f"Error initializing Composio client: {e}")
        return None


def list_available_toolkits(api_key: Optional[str] = None) -> List[Dict[str, str]]:
    """Fetch available toolkits from Composio instead of relying on a local catalog."""
    client = get_composio_client(api_key)
    if not client:
        return []

    try:
        response = client.toolkits.list(limit=250)
        toolkits = []
        for item in response.items:
            meta = getattr(item, "meta", None)
            toolkits.append({
                "slug": item.slug,
                "name": item.name,
                "description": getattr(meta, "description", "") or "",
            })
        return toolkits
    except Exception as e:
        print(f"Could not retrieve Composio toolkits: {e}")
        return []


def list_active_connections(
    user_id: str,
    api_key: Optional[str] = None,
) -> List[Dict[str, str]]:
    """Fetch active connected accounts from Composio and refresh local references."""
    client = get_composio_client(api_key)
    if not client:
        return []

    try:
        response = client.connected_accounts.list(
            user_ids=[user_id],
            statuses=["ACTIVE"],
        )
        accounts = []
        for account in response.items:
            toolkit = getattr(account, "toolkit", None)
            slug = getattr(toolkit, "slug", str(toolkit)) if toolkit else ""
            if not slug:
                continue

            account_id = str(getattr(account, "id", ""))
            db.upsert_app_connection(
                user_id=user_id,
                toolkit=slug,
                status="Active",
                connection_id=account_id or None,
                is_enabled=True,
            )
            accounts.append({
                "id": account_id,
                "toolkit": slug,
                "name": getattr(toolkit, "name", slug),
            })
        return accounts
    except Exception as e:
        print(f"Could not retrieve connected Composio accounts: {e}")
        return []


def get_or_create_session(
    user_id: str,
    toolkits: Optional[List[str]] = None,
    api_key: Optional[str] = None,
):
    """Create or retrieve a Composio session for the user with specified toolkits."""
    client = get_composio_client(api_key)
    if not client:
        return None

    try:
        session = client.create(
            user_id=user_id,
            toolkits=toolkits if toolkits else None,
            manage_connections=True,
        )
        return session
    except Exception as e:
        print(f"Error creating Composio session for user {user_id}: {e}")
        return None


def get_toolkit_statuses(
    user_id: str,
    toolkits: Optional[List[str]] = None,
    api_key: Optional[str] = None,
) -> Dict[str, Dict[str, Any]]:
    """
    Check connection status for a set of toolkits for a specific user.
    Returns mapping: toolkit_slug -> {'connected': bool, 'status': str, 'name': str}
    """
    client = get_composio_client(api_key)
    result = {}
    if not client:
        return result

    try:
        # Check through session toolkits if possible
        session = client.create(user_id=user_id, manage_connections=True)
        details = session.toolkits(toolkits=toolkits)

        for item in details.items:
            is_active = False
            status_text = "Not Connected"
            if item.is_no_auth:
                is_active = True
                status_text = "No Auth Needed"
            elif item.connection and item.connection.is_active:
                is_active = True
                status_text = "Active"
            elif item.connection and item.connection.connected_account:
                status_text = item.connection.connected_account.status or "Pending"

            result[item.slug] = {
                "name": item.name,
                "connected": is_active,
                "status": status_text,
                "is_no_auth": item.is_no_auth,
            }
            # Record in SQLite database
            db.upsert_app_connection(
                user_id=user_id,
                toolkit=item.slug,
                status=status_text,
            )

        # Also sync all active connected accounts directly for this user
        try:
            active_accounts = client.connected_accounts.list(user_ids=[user_id], statuses=["ACTIVE"])
            if active_accounts and hasattr(active_accounts, "items"):
                for acc in active_accounts.items:
                    tk_slug = getattr(acc.toolkit, "slug", str(acc.toolkit)) if hasattr(acc, "toolkit") and acc.toolkit else None
                    if tk_slug:
                        db.upsert_app_connection(
                            user_id=user_id,
                            toolkit=tk_slug,
                            status="Active",
                            connection_id=acc.id,
                        )
                        result[tk_slug] = {
                            "name": tk_slug.capitalize(),
                            "connected": True,
                            "status": "Active",
                            "is_no_auth": False,
                        }
        except Exception as e:
            print(f"Notice syncing active connected accounts: {e}")
    except Exception as e:
        print(f"Error checking toolkit statuses: {e}")

    return result


def initiate_connection(
    user_id: str,
    toolkit_slug: str,
    api_key: Optional[str] = None,
    callback_url: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """
    Initiate OAuth authentication for a given toolkit.
    Returns dict with connection request details including redirect_url.
    """
    client = get_composio_client(api_key)
    if not client:
        return None

    try:
        session = client.create(user_id=user_id, manage_connections=True)
        req = session.authorize(
            toolkit=toolkit_slug,
            callback_url=callback_url,
        )
        return {
            "id": req.id,
            "redirect_url": req.redirect_url,
            "status": req.status,
            "toolkit": toolkit_slug,
        }
    except Exception as e:
        print(f"Error initiating connection for {toolkit_slug}: {e}")
        return None


def check_connection_status(
    connection_id: str,
    api_key: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Check the current status of a connection by ID.
    Uses client.connected_accounts.get(nanoid=connection_id).
    """
    client = get_composio_client(api_key)
    if not client or not connection_id:
        return {"status": "Unknown", "connected": False}

    try:
        connection = client.connected_accounts.get(nanoid=connection_id)
        status = connection.status
        is_active = (status == "ACTIVE")
        toolkit_slug = ""
        if hasattr(connection, "toolkit") and connection.toolkit:
            toolkit_slug = getattr(connection.toolkit, "slug", str(connection.toolkit))
        return {
            "status": "Active" if is_active else status,
            "connected": is_active,
            "id": connection_id,
            "toolkit": toolkit_slug,
        }
    except Exception as e:
        print(f"Error checking connection status for {connection_id}: {e}")
        return {"status": "Error", "connected": False, "error": str(e)}


def wait_for_connection(
    user_id: str,
    toolkit_slug: str,
    connection_id: str,
    api_key: Optional[str] = None,
    timeout: float = 5.0,
) -> Dict[str, Any]:
    """
    Check or wait for OAuth connection to complete by querying status.
    Uses client.connected_accounts.get(nanoid=connection_id).
    """
    client = get_composio_client(api_key)
    if not client:
        return {"status": "error", "connected": False, "error": "No API key"}

    import time

    try:
        connection = client.connected_accounts.get(nanoid=connection_id)
        status = connection.status

        if status == "ACTIVE":
            return {
                "status": "Active",
                "connected": True,
                "connection_id": connection_id,
                "account_id": connection.id if hasattr(connection, "id") else None,
            }
        elif status in ("EXPIRED", "REVOKED", "FAILED", "ERROR"):
            return {
                "status": status,
                "connected": False,
                "error": f"Connection entered terminal state: {status}",
            }

        # If not active and timeout specified, do brief polling
        if timeout > 0:
            deadline = time.time() + timeout
            poll_delay = 1.0
            while time.time() < deadline:
                time.sleep(poll_delay)
                connection = client.connected_accounts.get(nanoid=connection_id)
                status = connection.status
                if status == "ACTIVE":
                    return {
                        "status": "Active",
                        "connected": True,
                        "connection_id": connection_id,
                        "account_id": connection.id if hasattr(connection, "id") else None,
                    }
                elif status in ("EXPIRED", "REVOKED", "FAILED", "ERROR"):
                    return {
                        "status": status,
                        "connected": False,
                        "error": f"Connection entered terminal state: {status}",
                    }
                poll_delay = min(poll_delay * 1.5, 3.0)

        return {
            "status": status,
            "connected": (status == "ACTIVE"),
            "connection_id": connection_id,
        }

    except Exception as e:
        print(f"Error in wait_for_connection: {e}")
        return {"status": "error", "connected": False, "error": str(e)}


def get_langchain_tools(
    user_id: str,
    toolkits: Optional[List[str]] = None,
    api_key: Optional[str] = None,
) -> List[Any]:
    """
    Retrieve LangChain compatible tools for the selected toolkits and user.
    """
    session = get_or_create_session(user_id=user_id, toolkits=toolkits, api_key=api_key)
    if not session:
        return []

    try:
        tools = session.tools()
        return list(tools) if tools else []
    except Exception as e:
        print(f"Error fetching tools from Composio session: {e}")
        return []
