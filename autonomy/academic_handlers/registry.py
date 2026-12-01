"""
Academic handler registry.

Selects the right AcademicHandler from platform/goal/url/path hints.
Adding a new platform means: create a handler subclass, import it here,
and add it to _REGISTRY — no core executor changes required.
"""

from __future__ import annotations

import logging
import re
from typing import Optional, TYPE_CHECKING

from autonomy.academic_handlers.base import AcademicHandler

if TYPE_CHECKING:
    pass

logger = logging.getLogger("iris.academic_handlers.registry")

_D2L_DOMAINS = {"d2l.msu.edu", "d2l.", "desire2learn"}
_ZYBOOKS_DOMAINS = {"zybooks.com", "learn.zybooks", "zybooks"}
_CODIO_DOMAINS = {"codio.com", "codio.", "codio"}
_LOCAL_CODE_PATTERNS = [
    r"\b(fix|run|test|debug|execute|compile)\b.*\.(py|js|ts|java|c|cpp|go|rs|rb|sh)\b",
    r"\b\.(py|js|ts|java|c|cpp|go|rs|rb|sh)\b",
    r"(/Users|~/|\.\/|/home/|/tmp/).*\.(py|js|ts|java|c|cpp|go|rs|rb|sh)\b",
    r"\blocal\b.*\bcode\b",
    r"\bmy code\b",
    r"\bmy (file|script|program)\b",
]


def _goal_contains(goal: str, terms: set[str]) -> bool:
    goal_lower = goal.lower()
    return any(t in goal_lower for t in terms)


def _goal_matches_any(goal: str, patterns: list[str]) -> bool:
    for pat in patterns:
        if re.search(pat, goal, re.IGNORECASE):
            return True
    return False


def classify_platform(goal: str) -> str:
    """
    Classify which academic platform a goal targets.

    Returns one of: 'd2l', 'local_code', 'zybooks', 'codio', 'unknown'.
    This is a lightweight heuristic; _classify_goal() in task_planner does a
    deeper LLM-based classification and may override this result.
    """
    if _goal_contains(goal, _D2L_DOMAINS):
        return "d2l"
    if _goal_contains(goal, _ZYBOOKS_DOMAINS):
        return "zybooks"
    if _goal_contains(goal, _CODIO_DOMAINS):
        return "codio"
    if _goal_matches_any(goal, _LOCAL_CODE_PATTERNS):
        return "local_code"
    d2l_keywords = {"d2l", "brightspace", "desire2learn", "my courses", "course shell"}
    if _goal_contains(goal, d2l_keywords):
        return "d2l"
    assignment_keywords = {"assignment", "homework", "quiz", "exam", "discussion", "submit"}
    lms_keywords = {"upload", "turn in", "hand in", "d2l", "lms", "course"}
    if _goal_contains(goal, assignment_keywords) and _goal_contains(goal, lms_keywords):
        return "d2l"
    return "unknown"


class AcademicHandlerRegistry:
    """
    Registry that maps platform keys to handler instances.

    Handlers are registered once at module load; the registry is a singleton.
    """

    def __init__(self):
        self._handlers: dict[str, AcademicHandler] = {}

    def register(self, handler: AcademicHandler) -> None:
        self._handlers[handler.handler_key] = handler
        logger.debug("Registered academic handler: %s", handler.handler_key)

    def get(self, handler_key: str) -> Optional[AcademicHandler]:
        return self._handlers.get(handler_key)

    def get_for_platform(self, platform: str) -> Optional[AcademicHandler]:
        return self._handlers.get(platform)

    def get_for_goal(self, goal: str) -> Optional[AcademicHandler]:
        platform = classify_platform(goal)
        handler = self.get_for_platform(platform)
        if handler:
            logger.info("Handler selected for goal: %s → %s", platform, handler.handler_key)
        else:
            logger.debug("No handler found for platform '%s' (goal: %.80s)", platform, goal)
        return handler

    def available_keys(self) -> list[str]:
        return list(self._handlers.keys())


_REGISTRY = AcademicHandlerRegistry()


def _bootstrap_registry() -> None:
    """
    Register all available handlers.

    Import each handler module here. Handler modules that are not yet
    implemented can be skipped with a try/except; new ones are added by
    importing them and calling _REGISTRY.register().
    """
    try:
        from autonomy.academic_handlers.d2l import D2LHandler
        _REGISTRY.register(D2LHandler())
        logger.debug("Registered D2LHandler")
    except ImportError:
        logger.debug("D2LHandler not yet available — skipping")
    except Exception as exc:
        logger.warning("Failed to register D2LHandler: %s", exc)

    try:
        from autonomy.academic_handlers.local_code import LocalCodeHandler
        _REGISTRY.register(LocalCodeHandler())
        logger.debug("Registered LocalCodeHandler")
    except ImportError:
        logger.debug("LocalCodeHandler not yet available — skipping")
    except Exception as exc:
        logger.warning("Failed to register LocalCodeHandler: %s", exc)


_bootstrap_registry()


def get_handler_for_goal(goal: str) -> Optional[AcademicHandler]:
    """Convenience top-level accessor for the global registry."""
    return _REGISTRY.get_for_goal(goal)


def get_handler_by_key(key: str) -> Optional[AcademicHandler]:
    """Convenience top-level accessor for direct key lookup."""
    return _REGISTRY.get(key)
