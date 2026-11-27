"""
SQLite general datastore for Allworkbot.
Handles sessions, chat/task message histories, app connection metadata, and app settings.
"""

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

DB_FILE = Path(__file__).parent / "allworkbot.db"


@contextmanager
def get_db(db_path: Optional[Path] = None):
    """Context manager for thread-safe SQLite connection."""
    configured_path = db_path or Path(os.getenv("ALLWORKBOT_DB_PATH", str(DB_FILE))).expanduser()
    configured_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(configured_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Optional[Path] = None) -> None:
    """Initialize database tables if they do not exist."""
    with get_db(db_path) as conn:
        cursor = conn.cursor()

        # Sessions table
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS sessions (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )

        # Messages / Task logs table
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                tool_calls_json TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
            )
            """
        )

        # App connections tracking table
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS app_connections (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                toolkit TEXT NOT NULL,
                status TEXT NOT NULL,
                redirect_url TEXT,
                is_enabled INTEGER DEFAULT 1,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(user_id, toolkit)
            )
            """
        )

        # Migration: ensure is_enabled column exists
        cursor.execute("PRAGMA table_info(app_connections)")
        columns = [row["name"] for row in cursor.fetchall()]
        if "is_enabled" not in columns:
            cursor.execute("ALTER TABLE app_connections ADD COLUMN is_enabled INTEGER DEFAULT 1")

        # Toolkits catalog & metadata table
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS toolkits_metadata (
                slug TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                icon TEXT,
                logo TEXT,
                category TEXT,
                description TEXT,
                no_auth INTEGER DEFAULT 0,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )

        # App settings table
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )


def create_session(session_id: str, title: str = "New Task") -> Dict[str, Any]:
    """Create a new session."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "INSERT INTO sessions (id, title, created_at, updated_at) VALUES (?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
            (session_id, title),
        )
        return {"id": session_id, "title": title}


def list_sessions() -> List[Dict[str, Any]]:
    """List all sessions ordered by updated_at desc."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT id, title, created_at, updated_at FROM sessions ORDER BY updated_at DESC")
        return [dict(row) for row in cursor.fetchall()]


def delete_session(session_id: str) -> None:
    """Delete a session and all its messages."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
        cursor.execute("DELETE FROM sessions WHERE id = ?", (session_id,))


def update_session_title(session_id: str, title: str) -> None:
    """Update title for an existing session."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE sessions SET title = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (title, session_id),
        )


def add_message(
    session_id: str,
    role: str,
    content: str,
    tool_calls: Optional[List[Dict[str, Any]]] = None,
) -> int:
    """Add a message or task result to a session."""
    tool_calls_json = json.dumps(tool_calls) if tool_calls else None
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO messages (session_id, role, content, tool_calls_json, created_at)
            VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
            """,
            (session_id, role, content, tool_calls_json),
        )
        cursor.execute(
            "UPDATE sessions SET updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (session_id,),
        )
        return cursor.lastrowid or 0


def get_messages(session_id: str) -> List[Dict[str, Any]]:
    """Retrieve all messages for a session."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT id, session_id, role, content, tool_calls_json, created_at
            FROM messages
            WHERE session_id = ?
            ORDER BY id ASC
            """,
            (session_id,),
        )
        rows = cursor.fetchall()
        result = []
        for row in rows:
            d = dict(row)
            if d.get("tool_calls_json"):
                try:
                    d["tool_calls"] = json.loads(d["tool_calls_json"])
                except Exception:
                    d["tool_calls"] = None
            else:
                d["tool_calls"] = None
            result.append(d)
        return result


def save_setting(key: str, value: str) -> None:
    """Persist a setting key-value pair."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO settings (key, value, updated_at)
            VALUES (?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = CURRENT_TIMESTAMP
            """,
            (key, value),
        )


def get_setting(key: str, default: Optional[str] = None) -> Optional[str]:
    """Retrieve a setting value by key."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT value FROM settings WHERE key = ?", (key,))
        row = cursor.fetchone()
        return row["value"] if row else default


def upsert_app_connection(
    user_id: str,
    toolkit: str,
    status: str,
    redirect_url: Optional[str] = None,
    connection_id: Optional[str] = None,
    is_enabled: Optional[bool] = None,
) -> None:
    """Track app connection status in local SQLite."""
    conn_id = connection_id or f"{user_id}_{toolkit}"
    with get_db() as conn:
        cursor = conn.cursor()
        enabled_val = 1 if is_enabled is None or is_enabled else 0
        cursor.execute(
            """
            INSERT INTO app_connections (id, user_id, toolkit, status, redirect_url, is_enabled, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(user_id, toolkit) DO UPDATE SET
                id = CASE WHEN excluded.id NOT LIKE '%_%' OR app_connections.id LIKE '%_%' THEN excluded.id ELSE app_connections.id END,
                status = excluded.status,
                redirect_url = COALESCE(excluded.redirect_url, app_connections.redirect_url),
                is_enabled = COALESCE(?, app_connections.is_enabled),
                updated_at = CURRENT_TIMESTAMP
            """,
            (conn_id, user_id, toolkit, status, redirect_url, enabled_val, 1 if is_enabled else (0 if is_enabled is False else None)),
        )


def set_toolkit_enabled(user_id: str, toolkit: str, is_enabled: bool) -> None:
    """Set the enabled/disabled state of a toolkit for a user."""
    conn_id = f"{user_id}_{toolkit}"
    enabled_val = 1 if is_enabled else 0
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO app_connections (id, user_id, toolkit, status, is_enabled, updated_at)
            VALUES (?, ?, ?, 'Not Connected', ?, CURRENT_TIMESTAMP)
            ON CONFLICT(user_id, toolkit) DO UPDATE SET
                is_enabled = excluded.is_enabled,
                updated_at = CURRENT_TIMESTAMP
            """,
            (conn_id, user_id, toolkit, enabled_val),
        )


def get_all_toolkit_configs(user_id: str) -> Dict[str, Dict[str, Any]]:
    """Get all toolkit configurations (status, enabled state, redirect_url) for a user."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id, user_id, toolkit, status, redirect_url, is_enabled, updated_at FROM app_connections WHERE user_id = ?",
            (user_id,),
        )
        configs = {}
        for row in cursor.fetchall():
            d = dict(row)
            d["is_enabled"] = bool(d.get("is_enabled", 1))
            configs[d["toolkit"]] = d
        return configs


def get_enabled_toolkits(user_id: str, default_toolkits: Optional[List[str]] = None) -> List[str]:
    """Return the list of toolkits currently enabled in the database for the user."""
    configs = get_all_toolkit_configs(user_id)
    enabled = []
    
    # Check default toolkits if not yet in database
    if default_toolkits:
        for slug in default_toolkits:
            if slug in configs:
                if configs[slug]["is_enabled"]:
                    enabled.append(slug)
            else:
                # Default to enabled if never configured
                enabled.append(slug)
                set_toolkit_enabled(user_id, slug, True)
    else:
        for slug, cfg in configs.items():
            if cfg.get("is_enabled"):
                enabled.append(slug)
                
    return enabled


def get_app_connections(user_id: str) -> List[Dict[str, Any]]:
    """Get all connection states for a user."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id, user_id, toolkit, status, redirect_url, is_enabled, updated_at FROM app_connections WHERE user_id = ?",
            (user_id,),
        )
        return [dict(row) for row in cursor.fetchall()]


def bulk_upsert_toolkits_metadata(toolkits: List[Dict[str, Any]]) -> None:
    """Store or update metadata for multiple toolkits in SQLite."""
    with get_db() as conn:
        cursor = conn.cursor()
        for tk in toolkits:
            cursor.execute(
                """
                INSERT INTO toolkits_metadata (slug, name, icon, logo, category, description, no_auth, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(slug) DO UPDATE SET
                    name = excluded.name,
                    icon = COALESCE(excluded.icon, toolkits_metadata.icon),
                    logo = COALESCE(excluded.logo, toolkits_metadata.logo),
                    category = COALESCE(excluded.category, toolkits_metadata.category),
                    description = COALESCE(excluded.description, toolkits_metadata.description),
                    no_auth = excluded.no_auth,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (
                    tk["slug"],
                    tk.get("name", tk["slug"]),
                    tk.get("icon", "📦"),
                    tk.get("logo"),
                    tk.get("category", "General"),
                    tk.get("description", ""),
                    1 if tk.get("no_auth") else 0,
                ),
            )


def get_stored_toolkits(query: Optional[str] = None, category: Optional[str] = None) -> List[Dict[str, Any]]:
    """Search stored toolkits by query string and/or category."""
    with get_db() as conn:
        cursor = conn.cursor()
        sql = "SELECT slug, name, icon, logo, category, description, no_auth FROM toolkits_metadata WHERE 1=1"
        params = []
        if query:
            sql += " AND (slug LIKE ? OR name LIKE ? OR description LIKE ?)"
            pattern = f"%{query.strip()}%"
            params.extend([pattern, pattern, pattern])
        if category and category.lower() != "all":
            sql += " AND category = ?"
            params.append(category)

        sql += " ORDER BY name ASC"
        cursor.execute(sql, params)
        rows = cursor.fetchall()
        result = []
        for row in rows:
            d = dict(row)
            d["no_auth"] = bool(d.get("no_auth", 0))
            result.append(d)
        return result
