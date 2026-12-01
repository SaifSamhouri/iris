from __future__ import annotations

import logging
import subprocess
import threading
import time
from dataclasses import dataclass

logger = logging.getLogger("iris.screen_state_context")

CACHE_TTL_SECONDS = 2.0


@dataclass(frozen=True)
class ScreenState:
    app: str = ""
    window_title: str = ""
    url: str = ""
    updated_at: float = 0.0


_STATE_LOCK = threading.Lock()
_STATE_CACHE = ScreenState()


def _run_applescript(script: str, timeout: float = 1.5) -> str:
    try:
        result = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return result.stdout.strip()
    except Exception as exc:
        logger.debug("AppleScript call failed: %s", exc)
        return ""


def _frontmost_app_and_title() -> tuple[str, str]:
    raw = _run_applescript(
        """
        tell application "System Events"
            set frontApp to ""
            set frontTitle to ""
            try
                set frontApp to name of first process whose frontmost is true
            end try
            if frontApp is not "" then
                try
                    tell process frontApp
                        if (count of windows) > 0 then
                            set frontTitle to name of front window
                        end if
                    end tell
                end try
            end if
            return frontApp & "|||" & frontTitle
        end tell
        """
    )
    if "|||" not in raw:
        return raw.strip(), ""
    app, title = raw.split("|||", 1)
    return app.strip(), title.strip()


def _browser_url(app: str) -> str:
    if app in {"Google Chrome", "Chromium", "Brave Browser", "Microsoft Edge"}:
        return _run_applescript(
            f'tell application "{app}" to return URL of active tab of front window'
        )
    if app == "Safari":
        return _run_applescript(
            'tell application "Safari" to return URL of front document'
        )
    return ""


def _fetch_state() -> ScreenState:
    app, window_title = _frontmost_app_and_title()
    url = _browser_url(app) if app else ""
    return ScreenState(
        app=app,
        window_title=window_title,
        url=url,
        updated_at=time.time(),
    )


def get_screen_state(force_refresh: bool = False) -> ScreenState:
    with _STATE_LOCK:
        return _STATE_CACHE


def _background_refresh_loop() -> None:
    """Continuously refresh the screen state cache in the background."""
    global _STATE_CACHE
    while True:
        try:
            fresh = _fetch_state()
            with _STATE_LOCK:
                _STATE_CACHE = fresh
        except Exception as exc:
            logger.debug("Background screen state refresh error: %s", exc)
        time.sleep(CACHE_TTL_SECONDS)


def _start_background_refresh() -> None:
    t = threading.Thread(target=_background_refresh_loop, daemon=True, name="iris.screen_state_refresh")
    t.start()


def prime_cache() -> ScreenState:
    global _STATE_CACHE
    fresh = _fetch_state()
    with _STATE_LOCK:
        _STATE_CACHE = fresh
    return fresh


# Start background refresh immediately at import time
_start_background_refresh()


def get_current_app() -> str:
    return get_screen_state().app


def _truncate(value: str, limit: int = 120) -> str:
    value = (value or "").strip()
    if len(value) <= limit:
        return value
    return value[: limit - 1].rstrip() + "…"


def get_screen_context_string() -> str:
    state = get_screen_state()
    if not state.app:
        return ""

    parts = [f"LIVE SCREEN: App={state.app}"]
    if state.window_title:
        parts.append(f"Window={_truncate(state.window_title)}")
    if state.url:
        parts.append(f"URL={_truncate(state.url)}")
    return " | ".join(parts)
