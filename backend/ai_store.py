"""Cloud persistence for AI provider, model, and key settings in Turso.

In cloud mode (when TURSO_DATABASE_URL is set), settings are stored in the
`ai_settings` table rather than an ephemeral container filesystem:
- `scope = "default"` holds the shared board/host fallback settings.
- `scope = "user:<profile_id>"` holds an individual browser's overrides,
  identified by an HttpOnly `board_ai_profile` cookie.
"""
from __future__ import annotations

import re
import uuid

DEFAULT_SCOPE = "default"
PROFILE_COOKIE = "board_ai_profile"
PROFILE_MAX_AGE = 60 * 60 * 24 * 365  # 1 year
PROFILE_ID_RE = re.compile(r"^[a-f0-9]{16,64}$")


def parse_profile_id(raw) -> str | None:
    if not isinstance(raw, str):
        return None
    cleaned = raw.strip().lower()
    return cleaned if PROFILE_ID_RE.fullmatch(cleaned) else None


def new_profile_id() -> str:
    return uuid.uuid4().hex


def user_scope(profile_id: str) -> str:
    return f"user:{profile_id}"


def load_scope(conn, scope: str, allowed_keys) -> dict[str, str]:
    allowed = set(allowed_keys)
    rows = conn.execute(
        "SELECT key, value FROM ai_settings WHERE scope = ?",
        (scope,),
    ).fetchall()
    return {
        r["key"]: r["value"]
        for r in rows
        if r["key"] in allowed and r["value"]
    }


def save_scope(conn, scope: str, updates: dict[str, str]):
    pairs = [(scope, k, v) for k, v in updates.items() if v]
    if not pairs:
        return
    conn.executemany(
        """INSERT INTO ai_settings (scope, key, value) VALUES (?, ?, ?)
           ON CONFLICT(scope, key) DO UPDATE SET value = excluded.value""",
        pairs,
    )
    conn.commit()


def clear_scope(conn, scope: str):
    conn.execute("DELETE FROM ai_settings WHERE scope = ?", (scope,))
    conn.commit()


def has_any_key(settings: dict[str, str]) -> bool:
    return any(k.endswith("_API_KEY") and bool(v) for k, v in settings.items())


def merge_settings(default_settings: dict[str, str], user_settings: dict[str, str]) -> dict[str, str]:
    return {**default_settings, **user_settings}
