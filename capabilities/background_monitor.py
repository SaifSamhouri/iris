"""
Background screen monitoring for Iris.

Starts a daemon thread that polls the screen for a condition and speaks via
Iris's voice system when the condition is met — non-blocking, so Iris can
keep talking/working while the monitor runs.

Usage:
    monitor_screen("the download is finished", "Your download is done, sir.")
    stop_monitoring()   # cancel all active monitors
"""

import json
import logging
import threading

logger = logging.getLogger("iris.background_monitor")

# monitor_id → threading.Event (set this to stop the monitor)
_monitors: dict = {}
_lock = threading.Lock()


def _next_id() -> str:
    with _lock:
        n = len(_monitors) + 1
        while f"monitor_{n}" in _monitors:
            n += 1
        return f"monitor_{n}"


def monitor_screen(
    description: str,
    message_when_met: str,
    interval: float = 5.0,
    max_wait: float = 300.0,
) -> str:
    """
    Start a daemon thread that polls the screen every `interval` seconds.
    When `description` becomes true on screen, speaks `message_when_met`
    through Iris's voice and stops. Times out after `max_wait` seconds.
    Returns immediately — does not block the main thread.
    """
    monitor_id = _next_id()
    stop_event = threading.Event()

    with _lock:
        _monitors[monitor_id] = stop_event

    def _run():
        import time
        from capabilities.screen_control import _ask_vision, _screenshot_b64
        import voice as _voice

        elapsed = 0.0
        while elapsed < max_wait and not stop_event.is_set():
            try:
                image_data, mime = _screenshot_b64()
                prompt = (
                    f'Is this condition currently visible or true on screen: "{description}"? '
                    'Reply with ONLY valid JSON (no markdown): '
                    '{"met": true, "description": "brief state"} or '
                    '{"met": false, "description": "brief state"}'
                )
                raw = _ask_vision(image_data, mime, prompt, max_tokens=80)
                if "```" in raw:
                    raw = raw.split("```")[1]
                    if raw.startswith("json"):
                        raw = raw[4:]
                result = json.loads(raw.strip())
                if result.get("met"):
                    with _lock:
                        _monitors.pop(monitor_id, None)
                    _voice.speak_text(message_when_met)
                    return
            except Exception as exc:
                logger.warning("Monitor %s check error: %s", monitor_id, exc)

            stop_event.wait(timeout=interval)
            elapsed += interval

        with _lock:
            removed = _monitors.pop(monitor_id, None)

        if removed is not None and elapsed >= max_wait:
            try:
                import voice as _voice
                _voice.speak_text(
                    f"Background monitor timed out after {int(max_wait)} seconds. "
                    f"'{description}' never appeared."
                )
            except Exception:
                pass

    thread = threading.Thread(target=_run, daemon=True, name=monitor_id)
    thread.start()

    return (
        f"Monitoring in the background for: '{description}'. "
        f"I'll alert you when it happens "
        f"(checking every {int(interval)}s, up to {int(max_wait)}s)."
    )


def stop_monitoring() -> str:
    """Stop all active background monitors immediately."""
    with _lock:
        count = len(_monitors)
        for ev in _monitors.values():
            ev.set()
        _monitors.clear()
    if count == 0:
        return "No active monitors to stop."
    return f"Stopped {count} background monitor(s)."


def list_active_monitors() -> str:
    """Return the names of all currently active background monitors."""
    with _lock:
        ids = list(_monitors.keys())
    if not ids:
        return "No active background monitors."
    return f"Active monitors: {', '.join(ids)}."
