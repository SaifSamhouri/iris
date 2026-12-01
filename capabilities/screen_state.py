"""
Screen session state — turn-local state for the computer-use executor.

Tracks the current screen task goal, app, recent failures, verified state,
and provides a global interruption flag so the user can cancel a running task.

Usage:
    from capabilities.screen_state import start_session, get_session, interrupt_session
"""

import time
import threading
import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

logger = logging.getLogger("iris.screen_state")

_lock = threading.Lock()
_current_session: Optional["ScreenSession"] = None


# ── Session model ─────────────────────────────────────────────────────────────

@dataclass
class ScreenSession:
    """
    Short-lived state for a single execute_screen_task run.

    Lives only for the duration of one task invocation — cleared when the
    task ends (successfully or not).
    """
    goal: str
    app: Optional[str] = None
    failed_methods: List[str] = field(default_factory=list)
    last_verified_state: Optional[str] = None
    step_count: int = 0
    interrupted: bool = False
    stop_reason: Optional[str] = None
    created_at: float = field(default_factory=time.time)

    def record_failure(self, method: str):
        if method and method not in self.failed_methods:
            self.failed_methods.append(method)

    def elapsed_seconds(self) -> float:
        return time.time() - self.created_at

    def to_dict(self) -> Dict[str, Any]:
        return {
            "goal": self.goal,
            "app": self.app,
            "step_count": self.step_count,
            "failed_methods": self.failed_methods,
            "last_verified_state": self.last_verified_state,
            "interrupted": self.interrupted,
            "elapsed_s": round(self.elapsed_seconds(), 1),
        }


# ── Session lifecycle ─────────────────────────────────────────────────────────

def start_session(goal: str, app: Optional[str] = None) -> ScreenSession:
    """Create and register a new screen session, replacing any existing one."""
    global _current_session
    session = ScreenSession(goal=goal, app=app)
    with _lock:
        _current_session = session
    logger.info("Screen session started: goal=%r app=%r", goal, app)
    return session


def get_session() -> Optional[ScreenSession]:
    """Return the active screen session, or None."""
    with _lock:
        return _current_session


def end_session():
    """Clear the active screen session."""
    global _current_session
    with _lock:
        if _current_session:
            logger.info(
                "Screen session ended: goal=%r steps=%d elapsed=%.1fs",
                _current_session.goal,
                _current_session.step_count,
                _current_session.elapsed_seconds(),
            )
        _current_session = None


def interrupt_session() -> str:
    """
    Signal the active session to stop at the next step boundary.
    Returns a status message.
    """
    global _current_session
    with _lock:
        if _current_session and not _current_session.interrupted:
            _current_session.interrupted = True
            logger.info("Screen session interrupted: goal=%r", _current_session.goal)
            return f"Stopping current task: '{_current_session.goal}'."
    return "No active screen task to cancel."


def is_interrupted() -> bool:
    """Return True if the active session has been interrupted."""
    with _lock:
        return bool(_current_session and _current_session.interrupted)


# ── Blocked-state detection ───────────────────────────────────────────────────

_BLOCKED_PATTERNS: Dict[str, List[str]] = {
    "2fa_required": [
        "verification code", "authenticator", "2-step", "two-factor", "two factor",
        "enter the code", "check your phone", "approve sign-in", "approve sign in",
        "security code", "one-time", "otp", "sms code",
    ],
    "permission_required": [
        "wants to access", "would like to access",
        "accessibility permission", "screen recording permission",
        "grant access to", "allow access to",
        "requires permission", "permission denied",
    ],
    "captcha_required": [
        "captcha", "verify you're human", "verify you are human",
        "i'm not a robot", "i am not a robot", "security check",
        "prove you're human", "prove you are human", "recaptcha",
    ],
    "login_required": [
        "sign in to continue", "please sign in", "please log in",
        "login required", "incorrect password", "wrong password",
        "account not found", "invalid credentials",
    ],
}

_BLOCKED_MESSAGES: Dict[str, str] = {
    "2fa_required": (
        "I need your help — the page is asking for two-factor authentication. "
        "Please approve the sign-in on your device or enter the code, then let me know when you're ready."
    ),
    "permission_required": (
        "I don't have the permission I need to continue. "
        "Please approve the access request or check System Settings, then ask me to try again."
    ),
    "captcha_required": (
        "There's a CAPTCHA that needs to be solved manually. "
        "Please complete it and let me know when the page is ready."
    ),
    "login_required": (
        "The page is asking for login credentials I don't have. "
        "Please sign in manually or provide your credentials so I can continue."
    ),
    "interrupted": "Stopped the current screen task.",
    "budget_exhausted": (
        "I ran out of steps without finishing the task. "
        "You can ask me to continue or try a more specific approach."
    ),
    "blocked": "I got stuck and couldn't proceed further.",
    "error": "An unexpected error occurred.",
    "complete": "Done.",
}


def detect_blocked_state(text: str) -> Optional[str]:
    """
    Scan verification or screen text for known blocked states.

    Returns a stop-reason key ("2fa_required", "permission_required", etc.)
    or None if no blocked state is detected.
    """
    if not text:
        return None
    text_lower = text.lower()
    for reason, patterns in _BLOCKED_PATTERNS.items():
        if any(p in text_lower for p in patterns):
            logger.info("Blocked state detected: %s", reason)
            return reason
    return None


def blocked_state_message(stop_reason: str) -> str:
    """Return a natural-language explanation for a given stop reason."""
    return _BLOCKED_MESSAGES.get(stop_reason, _BLOCKED_MESSAGES["blocked"])
