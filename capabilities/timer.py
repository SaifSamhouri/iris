"""Timer capability — background countdown timers that speak when done."""

import threading
import time
from typing import Dict

_active_timers: Dict[str, Dict] = {}
_timer_counter = 0
_timer_lock = threading.Lock()


def _format_duration(seconds: float) -> str:
    """Format seconds into natural language (e.g. '1 minute 30 seconds')."""
    seconds = int(seconds)
    h = seconds // 3600
    m = (seconds % 3600) // 60
    s = seconds % 60
    parts = []
    if h:
        parts.append(f"{h} hour{'s' if h != 1 else ''}")
    if m:
        parts.append(f"{m} minute{'s' if m != 1 else ''}")
    if s and not h:
        parts.append(f"{s} second{'s' if s != 1 else ''}")
    return " ".join(parts) or "0 seconds"


def _fire(timer_id: str):
    """Called when a timer expires. Announce it and clean up."""
    with _timer_lock:
        timer_info = _active_timers.pop(timer_id, None)
        if not timer_info:
            return
        label = timer_info.get("label", "")

    # Import here to avoid circular imports
    from voice import speak_text

    if label:
        speak_text(f"Time's up — {label}!")
    else:
        speak_text("Time's up!")


def set_timer(duration_seconds: float, label: str = "") -> str:
    """Set a countdown timer. Returns confirmation message."""
    global _timer_counter

    with _timer_lock:
        # Cancel existing timer with same label
        if label:
            to_cancel = [tid for tid, info in _active_timers.items()
                        if info.get("label", "").lower() == label.lower()]
            for tid in to_cancel:
                _active_timers[tid]["timer"].cancel()
                del _active_timers[tid]

        # Generate unique timer ID
        _timer_counter += 1
        timer_id = f"timer_{_timer_counter}"

        # Create and start the timer
        timer = threading.Timer(duration_seconds, _fire, args=[timer_id])
        timer.start()

        # Store timer info
        _active_timers[timer_id] = {
            "timer": timer,
            "label": label,
            "end_time": time.time() + duration_seconds,
            "duration_seconds": duration_seconds,
        }

    # Format confirmation message
    duration_str = _format_duration(duration_seconds)
    if label:
        return f"{label.capitalize()} timer set for {duration_str}."
    return f"Timer set for {duration_str}."


def cancel_timer(label_or_id: str = "") -> str:
    """Cancel an active timer by label or ID. Cancel all if empty."""
    with _timer_lock:
        if not label_or_id or label_or_id.lower() == "all":
            # Cancel all timers
            count = len(_active_timers)
            for timer_info in _active_timers.values():
                timer_info["timer"].cancel()
            _active_timers.clear()
            if count == 0:
                return "No active timers to cancel."
            return f"Cancelled {count} timer{'s' if count != 1 else ''}."
        else:
            # Find by label (case-insensitive partial match) or exact ID match
            to_cancel = None
            for tid, info in _active_timers.items():
                if tid == label_or_id:
                    to_cancel = tid
                    break
                if label_or_id.lower() in info.get("label", "").lower():
                    to_cancel = tid
                    break

            if to_cancel:
                _active_timers[to_cancel]["timer"].cancel()
                label = _active_timers[to_cancel].get("label", "")
                del _active_timers[to_cancel]
                if label:
                    return f"Cancelled {label} timer."
                return "Timer cancelled."
            return "No matching timer found."


def get_timers() -> str:
    """Get status of all active timers."""
    with _timer_lock:
        if not _active_timers:
            return "No active timers."

        count = len(_active_timers)
        if count == 1:
            timer_info = list(_active_timers.values())[0]
            remaining = timer_info["end_time"] - time.time()
            label = timer_info.get("label", "")
            duration_str = _format_duration(max(0, remaining))
            if label:
                return f"You have 1 timer: {label} — {duration_str} remaining."
            return f"You have 1 timer: {duration_str} remaining."
        else:
            parts = []
            for tid, info in _active_timers.items():
                remaining = info["end_time"] - time.time()
                label = info.get("label", "")
                duration_str = _format_duration(max(0, remaining))
                if label:
                    parts.append(f"{label}: {duration_str}")
                else:
                    parts.append(f"Timer {tid}: {duration_str}")
            return f"You have {count} timers: {', '.join(parts)}."
