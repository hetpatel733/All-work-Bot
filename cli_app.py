"""
Menu-driven terminal interface for Allworkbot.
No Streamlit, direct retrieval of apps from Composio, persistent connections,
and single-session chat continuity across commands in the same run.
"""

import os
import sys
import webbrowser
from typing import Any, Dict, List, Optional
from dotenv import load_dotenv
from rich.console import Console
from rich.markdown import Markdown

# Ensure environment is loaded from .env
load_dotenv()

import db
import composio_service
import agent

console = Console()


def get_user_id() -> str:
    """Read user identifier configured in .env."""
    return os.getenv("COMPOSIO_USER_ID", "default_user").strip() or "default_user"


def get_gemini_model() -> str:
    """Read Gemini model configured in .env."""
    return os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip() or "gemini-2.5-flash"


def load_and_sync_connected_toolkits(user_id: str, composio_key: str) -> List[str]:
    """
    Directly query Composio for active connections for this user.
    Persist their references in SQLite so they remain active.
    """
    if not composio_key:
        return []

    accounts = composio_service.list_active_connections(user_id=user_id, api_key=composio_key)
    toolkits = sorted({acc["toolkit"] for acc in accounts if acc.get("toolkit")})
    return toolkits


def display_connected_apps(user_id: str, composio_key: str) -> List[str]:
    """Display active connections fetched directly from Composio & SQLite."""
    print("\n--- 🔌 Connected Applications ---")
    if not composio_key:
        print("⚠️ COMPOSIO_API_KEY missing in .env. Cannot query connected apps.")
        return []

    active_toolkits = load_and_sync_connected_toolkits(user_id, composio_key)
    if active_toolkits:
        print(f"User: {user_id}")
        for idx, tk in enumerate(active_toolkits, 1):
            print(f"  [{idx}] {tk.capitalize()} ({tk}) - 🟢 Active")
    else:
        print(f"No active connected apps found for user '{user_id}'.")
        print("Use option (3) to search and connect an app.")
    return active_toolkits


def connect_new_app(user_id: str, composio_key: str) -> None:
    """Search and connect any app directly from Composio (1,500+ available)."""
    print("\n--- ➕ Connect New App via Composio ---")
    if not composio_key:
        print("⚠️ COMPOSIO_API_KEY missing in .env.")
        return

    # Direct retrieval from Composio
    print("Fetching available toolkits directly from Composio...")
    all_toolkits = composio_service.list_available_toolkits(api_key=composio_key)
    
    query = input("\nSearch toolkits (e.g. github, slack, notion, gmail, sheets) [or Enter for top]: ").strip().lower()
    if query:
        matches = [tk for tk in all_toolkits if query in tk["slug"].lower() or query in tk["name"].lower()][:15]
    else:
        matches = all_toolkits[:15]

    if not matches and query:
        print(f"No direct search matches for '{query}'. You can still try entering '{query}' directly.")
        target_slug = query
    elif matches:
        print("\nSelect from matches:")
        for i, item in enumerate(matches, 1):
            desc = f" - {item['description'][:60]}..." if item.get("description") else ""
            print(f"  [{i}] {item['name']} ({item['slug']}){desc}")
        
        choice = input("\nEnter number to connect, or type custom slug (or 'c' to cancel): ").strip()
        if choice.lower() == 'c' or not choice:
            return
        if choice.isdigit() and 1 <= int(choice) <= len(matches):
            target_slug = matches[int(choice) - 1]["slug"]
        else:
            target_slug = choice.lower()
    else:
        target_slug = input("Enter toolkit slug (or 'c' to cancel): ").strip().lower()
        if target_slug == 'c' or not target_slug:
            return

    print(f"\nInitiating authorization for '{target_slug}'...")
    conn_req = composio_service.initiate_connection(
        user_id=user_id,
        toolkit_slug=target_slug,
        api_key=composio_key,
    )

    if not conn_req or not conn_req.get("redirect_url"):
        print(f"❌ Failed to generate connection request for '{target_slug}'. Please check the slug name.")
        return

    auth_url = conn_req["redirect_url"]
    conn_id = conn_req.get("id")

    print("\n" + "=" * 60)
    print("👉 AUTHORIZATION LINK:")
    print(auth_url)
    print("=" * 60)
    print("Opening in browser automatically...")
    try:
        webbrowser.open(auth_url)
    except Exception:
        pass

    db.upsert_app_connection(
        user_id=user_id,
        toolkit=target_slug,
        status="INITIATED",
        redirect_url=auth_url,
        connection_id=conn_id,
    )

    while True:
        act = input("\nPress [Enter] to verify connection status, or 'q' to finish later: ").strip()
        if act.lower() == 'q':
            break

        status_info = composio_service.check_connection_status(conn_id, composio_key)
        if status_info.get("connected"):
            db.upsert_app_connection(
                user_id=user_id,
                toolkit=target_slug,
                status="Active",
                connection_id=conn_id,
                is_enabled=True,
            )
            print(f"🎉 Successfully connected and activated {target_slug.capitalize()}!")
            break
        else:
            print(f"Status: {status_info.get('status', 'Pending authorization')} - Please finish OAuth in browser.")


def chat_session_loop(user_id: str, composio_key: str, gemini_key: str, model_name: str) -> None:
    """
    Interactive chat loop with in-memory conversation state for this session.
    Tool connections are active on-the-go.
    """
    session_context = agent.AgentSessionContext()

    # Refresh active connections directly from Composio on launch
    active_toolkits = load_and_sync_connected_toolkits(user_id, composio_key)

    print("\n" + "=" * 60)
    print(f"💬 Allworkbot Chat Session [User: {user_id}]")
    print(f"🤖 Gemini Model: {model_name}")
    print(f"⚡ Connected Tools ({len(active_toolkits)}): {', '.join(active_toolkits) if active_toolkits else 'None'}")
    print("Type your task/question. Enter '/menu' to return to menu, '/exit' to quit.")
    print("=" * 60)

    while True:
        try:
            user_input = input("You> ").strip()
        except (KeyboardInterrupt, EOFError):
            print("\nReturning to menu...")
            break

        if not user_input:
            continue
        if user_input.lower() == "/menu":
            break
        if user_input.lower() == "/exit":
            print("Exiting Allworkbot. Goodbye!")
            sys.exit(0)

        print("\n⏳ Processing with agent & tools...")

        def cli_callback(event_type: str, data: Any):
            if event_type == "status":
                print(f"  [Status] {data}")
            elif event_type == "tool_call":
                print(f"  [Tool Call] ⚙️ {data.get('name')}")
            elif event_type == "tool_result":
                print(f"  [Tool Result] ✅ {data.get('name')}")
            elif event_type == "warning":
                print(f"  [Warning] ⚠️ {data}")

        result = agent.execute_agent_task(
            prompt=user_input,
            user_id=user_id,
            toolkits=active_toolkits,
            gemini_api_key=gemini_key,
            composio_api_key=composio_key,
            model_name=model_name,
            callback=cli_callback,
            session_context=session_context,
        )

        content = result.get("content", "")

        console.print("\n🤖 Allworkbot>")
        console.print(Markdown(content))
        print()


def main():
    """Main terminal menu entrypoint."""
    # Initialize SQLite database
    db.init_db()

    user_id = get_user_id()
    gemini_key = os.getenv("GEMINI_API_KEY", "")
    composio_key = os.getenv("COMPOSIO_API_KEY", "")
    gemini_model = get_gemini_model()

    # Pre-sync any active connections from Composio for this user
    if composio_key:
        load_and_sync_connected_toolkits(user_id, composio_key)

    while True:
        print("\n========================================")
        print("          ⚡ ALLWORKBOT TERMINAL ⚡       ")
        print("========================================")
        print(f"User ID:      {user_id}")
        print(f"Gemini Model: {gemini_model} ({'✅ Configured' if gemini_key else '❌ Missing Key'})")
        print(f"Composio API: {'✅ Configured' if composio_key else '❌ Missing Key'}")
        print("----------------------------------------")
        print("1. 💬 Start / Continue Chat Session")
        print("2. 🔌 View Connected Apps (Direct from Composio)")
        print("3. ➕ Connect New App (Search 1500+ on Composio)")
        print("4. 🔄 Refresh App Connections")
        print("5. 🚪 Exit")
        print("========================================")

        try:
            choice = input("Enter choice (1-5): ").strip()
        except (KeyboardInterrupt, EOFError):
            print("\nExiting. Goodbye!")
            break

        if choice == "1":
            chat_session_loop(user_id, composio_key, gemini_key, gemini_model)
        elif choice == "2":
            display_connected_apps(user_id, composio_key)
        elif choice == "3":
            connect_new_app(user_id, composio_key)
        elif choice == "4":
            print("\nSyncing connections directly with Composio...")
            active = load_and_sync_connected_toolkits(user_id, composio_key)
            print(f"✅ Sync complete! Active connections: {', '.join(active) if active else 'None'}")
        elif choice == "5":
            print("Exiting Allworkbot. Goodbye!")
            break
        else:
            print("Invalid choice. Please enter a number 1 to 5.")


if __name__ == "__main__":
    main()
