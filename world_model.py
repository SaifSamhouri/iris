"""
World model for Iris — authoritative facts and ephemeral state.

Two tiers:
  1. Authoritative (stable, rarely change): contact aliases, user preferences.
     Stored in iris_world.json — edit to update without code changes.
     Iris auto-reloads the file on change.

  2. Ephemeral (session state): upcoming calendar events.
     Fetched live and cached for 5 minutes.

Injection is selective — only what is relevant to the current turn.
Relevance is determined by which tools were actually called, not keywords.
This avoids re-introducing keyword-matching brittleness at the context layer.

iris_world.json schema:
  {
    "contacts": {"alias": "Full Name"},   e.g. "mom": "Jayne Samhouri"
    "defaults": {
      "browser": "Google Chrome",
      "calendar": "Home",
      "home_city": "Lansing, Michigan"
    },
    "home": {"room": "bedroom"}
  }
"""

import json
import logging
import os
import time
from threading import Lock

logger = logging.getLogger("iris.world_model")

_WORLD_FILE = "iris_world.json"

_DEFAULTS: dict = {
    "contacts": {},
    "defaults": {
        "browser": "Google Chrome",
        "calendar": "Home",
        "home_city": "Lansing, Michigan",
    },
    "home": {"room": "bedroom"},
}

_lock = Lock()
_cache: dict = {}
_mtime: float = 0.0


def _load() -> dict:
    global _cache, _mtime
    with _lock:
        try:
            if os.path.exists(_WORLD_FILE):
                mt = os.path.getmtime(_WORLD_FILE)
                if mt != _mtime:
                    with open(_WORLD_FILE, encoding="utf-8") as f:
                        _cache = json.load(f)
                    _mtime = mt
                    logger.info("iris_world.json reloaded")
                return _cache
        except Exception as exc:
            logger.warning("iris_world.json read error: %s", exc)
    return _DEFAULTS


def get_world() -> dict:
    """Return merged world facts (file values override built-in defaults)."""
    data = _load()
    out: dict = {}
    for k, dv in _DEFAULTS.items():
        if isinstance(dv, dict):
            out[k] = {**dv, **(data.get(k) or {})}
        else:
            out[k] = data.get(k, dv)
    return out


# ── Ephemeral: upcoming calendar (cached 5 min) ────────────────────────────────

_cal_lock = Lock()
_cal_text: str = ""
_cal_ts: float = 0.0
_CAL_TTL = 300


def _fetch_calendar() -> str:
    try:
        from calendar_control import get_todays_events, get_tomorrows_events
        parts = []
        for label, fn in (("Today", get_todays_events), ("Tomorrow", get_tomorrows_events)):
            text = (fn() or "").strip()
            if text and not any(w in text.lower() for w in ("no event", "nothing scheduled", "none")):
                parts.append(f"{label}: {text[:220]}")
        return " | ".join(parts)
    except Exception as exc:
        logger.debug("Calendar fetch skipped: %s", exc)
        return ""


def get_upcoming_calendar() -> str:
    """Return cached upcoming-events string; refresh if older than 5 minutes."""
    global _cal_text, _cal_ts
    with _cal_lock:
        if time.time() - _cal_ts > _CAL_TTL:
            _cal_text = _fetch_calendar()
            _cal_ts = time.time()
        return _cal_text


# ── Selective synthesis context ────────────────────────────────────────────────

_COMM_TOOLS = frozenset({
    "send_message", "quick_reply",
    "read_last_message", "summarize_messages", "read_group_chat",
})
_CAL_TOOLS = frozenset({
    "add_calendar_event", "delete_calendar_event", "get_calendar",
})


def get_world_model_context(tool_names: set = None) -> str:
    """
    Return a compact, turn-relevant world model context string.

    tool_names — the set of tool names that ran this turn (post-execution).
    Uses actual tool names, not keywords, so relevance is precise and not brittle.

    Returns empty string when nothing is relevant to this turn.
    """
    if not tool_names:
        return ""

    world = get_world()
    parts: list[str] = []

    if _COMM_TOOLS & tool_names:
        contacts = world.get("contacts") or {}
        if contacts:
            aliases = ", ".join(
                f'"{a}" \u2192 {n}' for a, n in contacts.items() if a and n
            )
            if aliases:
                parts.append(f"Contact aliases: {aliases}")

    if _CAL_TOOLS & tool_names:
        cal_name = (world.get("defaults") or {}).get("calendar", "Home")
        parts.append(f"Default calendar: {cal_name}")
        upcoming = get_upcoming_calendar()
        if upcoming:
            parts.append(f"Upcoming: {upcoming}")

    return "\n".join(parts) if parts else ""
