"""
Session context tracker for Iris.

Two-tier monitoring:
  Lightweight (every 30s): active app + window title via AppleScript (~20ms)
  Heavy (every 5 min, only when app is stable): screen summary via vision LLM

Exposes:
  start_tracking()          — start background loop
  get_context_string()      — injectable string for LLM context
  answer_session_query()    — fast-path handler for "what am I working on?" queries
  get_app_duration()        — seconds in current app
  get_session_duration()    — total session seconds
  get_current_app()         — active app name
"""

from __future__ import annotations

import logging
import re
import subprocess
import threading
import time
from dataclasses import dataclass, field
from typing import Optional

from daily_context import record_app_session
from screen_state_context import get_screen_state, prime_cache
from task_manager import TASK_MANAGER

logger = logging.getLogger("iris.session")

POLL_INTERVAL     = 10    # seconds between lightweight polls
SCREEN_INTERVAL   = 300   # min seconds between screen summaries
SCREEN_STABLE_MIN = 5     # minutes app must be stable before screen capture

# Apps that are never interesting to track
_SKIP_APPS = frozenset({
    "Finder", "Dock", "SystemUIServer", "loginwindow", "Iris",
    "Control Center", "Notification Center", "WindowServer",
    "Spotlight", "Alfred", "Raycast",
})

# Apps considered "coding" for break detection
_CODE_APPS = frozenset({
    "Code", "Visual Studio Code", "Xcode", "IntelliJ IDEA", "PyCharm",
    "WebStorm", "CLion", "Sublime Text", "Atom", "Nova", "Cursor",
    "Terminal", "iTerm2", "iTerm",
})


# ─── Data model ───────────────────────────────────────────────────────────────

@dataclass
class _AppSlice:
    app: str
    document: str
    mins: int


@dataclass
class _SessionState:
    current_app: str        = ""
    current_document: str   = ""
    current_url: str        = ""
    app_since: float        = field(default_factory=time.time)
    session_start: float    = field(default_factory=time.time)
    app_history: list       = field(default_factory=list)   # list[_AppSlice]
    screen_summary: str     = ""
    screen_summary_time: float = 0.0


_STATE      = _SessionState()
_STATE_LOCK = threading.Lock()


# ─── AppleScript helpers ───────────────────────────────────────────────────────

def _clean_document(app: str, title: str) -> str:
    """Extract meaningful file/doc name from a raw window title."""
    if not title:
        return ""

    # VS Code / Cursor: "● brain.py — IrisOS" or "brain.py — IrisOS"
    if any(k in app for k in ("Code", "Cursor", "VSCode")):
        title = title.lstrip("● ").strip()
        return title.split(" — ")[0].strip() if " — " in title else title

    # Xcode: "IrisOS — Running MyScheme"
    if "Xcode" in app and " — " in title:
        return title.split(" — ")[0].strip()

    # Terminal / iTerm: "IrisOS — zsh"
    if any(k in app for k in ("Terminal", "iTerm")):
        return title.split(" — ")[0].strip() if " — " in title else title

    # Chrome / Safari / Firefox / Brave: strip " - Browser Name"
    for suffix in (
        " - Google Chrome", " - Safari", " - Firefox",
        " - Brave Browser", " - Microsoft Edge",
    ):
        if title.endswith(suffix):
            return title[: -len(suffix)].strip()

    return title


# ─── Poll cycle ───────────────────────────────────────────────────────────────

def _poll() -> None:
    state = get_screen_state()
    app = state.app
    raw_title = state.window_title
    if not app or app in _SKIP_APPS:
        return

    document = _clean_document(app, raw_title)
    url = state.url
    now = time.time()

    with _STATE_LOCK:
        if app != _STATE.current_app:
            prev_app = _STATE.current_app
            prev_document = _STATE.current_document
            # App switched — archive the previous slice
            if prev_app:
                mins_spent = int((now - _STATE.app_since) / 60)
                if mins_spent >= 1:
                    _STATE.app_history.append(
                        _AppSlice(prev_app, prev_document, mins_spent)
                    )
                    if len(_STATE.app_history) > 20:
                        _STATE.app_history = _STATE.app_history[-20:]
                else:
                    mins_spent = 0
            else:
                mins_spent = 0
 
            _STATE.current_app      = app
            _STATE.current_document = document
            _STATE.current_url      = url
            _STATE.app_since        = now
            _STATE.screen_summary   = ""   # invalidate on switch
            logger.debug("App switch → %s (%s)", app, document)
        else:
            prev_app = ""
            prev_document = ""
            mins_spent = 0
            _STATE.current_document = document
            _STATE.current_url      = url

    if prev_app and mins_spent >= 5:
        try:
            record_app_session(prev_app, mins_spent, prev_document)
        except Exception:
            pass


def _maybe_update_screen_summary() -> None:
    """Capture + summarise screen only when app has been stable long enough."""
    with _STATE_LOCK:
        mins_stable  = (time.time() - _STATE.app_since) / 60
        summary_age  = time.time() - _STATE.screen_summary_time
        app          = _STATE.current_app

    if mins_stable < SCREEN_STABLE_MIN or summary_age < SCREEN_INTERVAL:
        return
    if app in _SKIP_APPS:
        return

    try:
        from capabilities.screen import screen_awareness
        summary = screen_awareness("what am I working on", auto_context=True)
        if summary:
            with _STATE_LOCK:
                _STATE.screen_summary      = summary
                _STATE.screen_summary_time = time.time()
            logger.info("Screen summary updated for %s", app)
    except Exception as e:
        logger.debug("Screen summary skipped: %s", e)


# ─── Background loop ──────────────────────────────────────────────────────────

def _run_loop(stop_event: threading.Event) -> None:
    while not stop_event.is_set():
        try:
            _poll()
            _maybe_update_screen_summary()
        except Exception as e:
            logger.warning("Session poll error: %s", e)
        stop_event.wait(POLL_INTERVAL)


def start_tracking() -> None:
    TASK_MANAGER.start_loop("session_tracker", _run_loop)
    # Run one poll immediately so context is available right away
    try:
        prime_cache()
        _poll()
    except Exception:
        pass
    logger.info("Session tracker started")


# ─── Duration helpers ─────────────────────────────────────────────────────────

def _fmt(seconds: float) -> str:
    mins = int(seconds / 60)
    if mins < 1:
        return "just started"
    if mins < 60:
        return f"{mins} minute{'s' if mins != 1 else ''}"
    h, m = divmod(mins, 60)
    return f"{h}h {m}m" if m else f"{h} hour{'s' if h != 1 else ''}"


def get_app_duration() -> float:
    with _STATE_LOCK:
        return time.time() - _STATE.app_since


def get_session_duration() -> float:
    with _STATE_LOCK:
        return time.time() - _STATE.session_start


def get_current_app() -> str:
    fast_app = get_screen_state().app
    if fast_app:
        return fast_app
    with _STATE_LOCK:
        return _STATE.current_app


def is_coding_session() -> bool:
    """True if the current app is a code editor or terminal."""
    with _STATE_LOCK:
        return any(k in _STATE.current_app for k in _CODE_APPS)


# ─── Context string (injected into LLM context) ───────────────────────────────

def get_context_string() -> str:
    """
    Short injectable string describing current session state.
    Example:
      "Active: VS Code (brain.py — IrisOS) for 1h 22m | Recent: Chrome (34m), Terminal (12m)"
    Returns empty string if no data yet.
    """
    with _STATE_LOCK:
        app     = _STATE.current_app
        doc     = _STATE.current_document
        url     = _STATE.current_url
        since   = _STATE.app_since
        history = list(_STATE.app_history)
        screen  = _STATE.screen_summary

    if not app:
        return ""

    duration = _fmt(time.time() - since)
    display  = doc or url
    loc      = f" ({display})" if display else ""
    parts    = [f"Active: {app}{loc} for {duration}"]

    if history:
        recent     = history[-3:][::-1]
        recent_str = ", ".join(
            f"{h.app}{' (' + h.document + ')' if h.document else ''} ({h.mins}m)"
            for h in recent
        )
        parts.append(f"Recent: {recent_str}")

    if screen:
        parts.append(f"Screen: {screen[:100]}")

    return " | ".join(parts)


# ─── Fast-path answer for session queries ─────────────────────────────────────

_SESSION_RE = re.compile(
    r"\b("
    r"what (am i|was i) (working on|doing|in|looking at)"
    r"|what'?s? (open|active|on my screen now)"
    r"|how long (have i been|has it been|have i)"
    r"|what have i been doing"
    r"|what (app|program|application) (am i|are you|is) (in|open|using|running)"
    r"|what (project|file) (am i|are you) (in|on|working)"
    r"|what was i (just |previously )?doing"
    r")\b",
    re.I,
)


def answer_session_query(user_message: str) -> Optional[str]:
    """
    If the message is asking about the current session, return an answer directly.
    Returns None if the query is not a session question.
    """
    if not _SESSION_RE.search(user_message):
        return None

    with _STATE_LOCK:
        app      = _STATE.current_app
        doc      = _STATE.current_document
        url      = _STATE.current_url
        since    = _STATE.app_since
        history  = list(_STATE.app_history)
        sess_start = _STATE.session_start

    if not app:
        return "I haven't built up session data yet, sir. Give me a minute."

    duration     = _fmt(time.time() - since)
    sess_dur     = _fmt(time.time() - sess_start)
    display      = doc or url
    location     = f" on {display}" if display else ""

    response = f"You're in {app}{location}, and have been for {duration}."

    if history:
        prev = history[-1]
        prev_loc = f" ({prev.document})" if prev.document else ""
        response += f" Before that, {prev.app}{prev_loc} for {prev.mins} minutes."

    response += f" Total session: {sess_dur}."
    return response
