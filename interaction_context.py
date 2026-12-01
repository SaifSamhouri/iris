from __future__ import annotations

import logging
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Iterable, List, Sequence

from screen_state_context import get_screen_state

logger = logging.getLogger("iris.interaction_context")

MAX_RECENT_ACTIONS = 5
RECENT_ACTION_TTL_SECONDS = 120.0

_SENSITIVE_TOOLS = {
    "type_text",
    "chrome_fill_input",
    "chrome_fill_by_placeholder",
    "set_text_field_by_name",
    "autofill_login",
    "complete_2fa",
    "get_credential",
}

_COMPUTER_CONTROL_TOOLS = {
    "click_element",
    "type_text",
    "scroll_screen",
    "press_key",
    "press_hotkey",
    "perform_ui_action",
    "execute_screen_task",
    "open_application",
    "quit_application",
    "open_url",
    "close_tab",
    "new_tab",
    "search_google",
    "search_youtube",
    "chrome_click_element",
    "chrome_click_text",
    "chrome_fill_input",
    "chrome_fill_by_placeholder",
    "chrome_execute_js",
    "finder_navigate",
    "finder_open_item",
    "settings_open_pane",
    "settings_toggle_switch",
    "click_button",
    "click_menu_item",
    "set_text_field_by_name",
    "scroll_down",
    "right_click",
    "double_click",
    "hover",
    "spotlight_search",
    "watch_for",
    "drag_to",
    "click_accessible",
    "autofill_login",
    "complete_2fa",
    "cancel_screen_task",
}


@dataclass
class RecentAction:
    tool_name: str
    summary: str
    ok: bool
    timestamp: float
    app: str = ""
    window_title: str = ""
    user_message: str = ""


@dataclass
class InteractionState:
    recent_actions: List[RecentAction] = field(default_factory=list)


_STATE = InteractionState()
_STATE_LOCK = threading.Lock()


def _compact_whitespace(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").strip())


def _truncate(value: str, limit: int = 120) -> str:
    value = _compact_whitespace(value)
    if len(value) <= limit:
        return value
    return value[: limit - 1].rstrip() + "…"


def _safe_argument_fragment(tool_name: str, arguments: dict) -> str:
    if tool_name in _SENSITIVE_TOOLS:
        return ""

    for key in ("description", "goal", "query", "url", "name", "target", "service", "app_name"):
        value = arguments.get(key)
        if isinstance(value, str) and value.strip():
            return _truncate(value, 80)
    return ""


def _result_fragment(tool_name: str, result: dict) -> str:
    payload = result.get("result") if result.get("ok") else result.get("error")
    if isinstance(payload, dict):
        payload = payload.get("summary") or payload.get("issue_description") or str(payload)
    if tool_name in _SENSITIVE_TOOLS:
        return "completed" if result.get("ok") else "failed"
    return _truncate(str(payload or ""), 90)


def _summarize_tool_result(tool_name: str, arguments: dict, result: dict) -> str:
    action = tool_name.replace("_", " ")
    target = _safe_argument_fragment(tool_name, arguments)
    outcome = _result_fragment(tool_name, result)

    if target and outcome:
        return f"{action}: {target} -> {outcome}"
    if target:
        return f"{action}: {target}"
    if outcome:
        return f"{action}: {outcome}"
    return action


def record_tool_turn(user_message: str, tool_calls: Sequence[dict], tool_results: Sequence[dict]) -> None:
    if not tool_calls or not tool_results:
        return

    state = get_screen_state()
    now = time.time()
    new_actions: List[RecentAction] = []

    for tool_call, tool_result in zip(tool_calls, tool_results):
        function = tool_call.get("function") or {}
        tool_name = function.get("name") or tool_result.get("tool") or "tool"
        arguments = tool_result.get("arguments") or {}
        summary = _summarize_tool_result(tool_name, arguments, tool_result)
        new_actions.append(
            RecentAction(
                tool_name=tool_name,
                summary=summary,
                ok=bool(tool_result.get("ok")),
                timestamp=now,
                app=state.app,
                window_title=state.window_title,
                user_message=user_message,
            )
        )

    with _STATE_LOCK:
        _STATE.recent_actions.extend(new_actions)
        _STATE.recent_actions = [
            action
            for action in _STATE.recent_actions
            if (now - action.timestamp) <= RECENT_ACTION_TTL_SECONDS
        ][-MAX_RECENT_ACTIONS:]


def get_recent_actions(max_age_seconds: float = RECENT_ACTION_TTL_SECONDS) -> List[RecentAction]:
    now = time.time()
    with _STATE_LOCK:
        return [
            action
            for action in _STATE.recent_actions
            if (now - action.timestamp) <= max_age_seconds
        ]


def get_recent_action_context(max_age_seconds: float = RECENT_ACTION_TTL_SECONDS) -> str:
    actions = get_recent_actions(max_age_seconds=max_age_seconds)
    if not actions:
        return ""

    parts = []
    for action in reversed(actions[-3:]):
        location = ""
        if action.app:
            location = f" in {action.app}"
            if action.window_title:
                location += f" ({_truncate(action.window_title, 60)})"
        parts.append(f"{action.summary}{location}")
    return "RECENT ACTIONS: " + " | ".join(parts)


def last_used_computer_control_tool(max_age_seconds: float = 45.0) -> bool:
    actions = get_recent_actions(max_age_seconds=max_age_seconds)
    if not actions:
        return False
    return any(action.tool_name in _COMPUTER_CONTROL_TOOLS for action in actions)


def get_recent_tool_names(max_age_seconds: float = RECENT_ACTION_TTL_SECONDS) -> List[str]:
    return [action.tool_name for action in get_recent_actions(max_age_seconds=max_age_seconds)]
