import threading
from dataclasses import dataclass
from typing import Optional


@dataclass
class _PomodoroState:
    thread: Optional[threading.Thread] = None
    active: bool = False


_pomodoro_state = _PomodoroState()


def start_pomodoro(minutes=25):
    from voice import speak_text

    if _pomodoro_state.active:
        return "A focus session is already running. Say 'cancel focus session' to stop it."

    def _timer():
        _pomodoro_state.active = True
        import time

        time.sleep(minutes * 60)
        if _pomodoro_state.active:
            _pomodoro_state.active = False
            speak_text(f"Focus session complete. {minutes} minutes are up. Good work.")

    t = threading.Thread(target=_timer, daemon=True)
    t.start()
    _pomodoro_state.thread = t
    return f"Focus session started. {minutes} minutes on the clock. Go."


def cancel_pomodoro():
    if not _pomodoro_state.active:
        return "No focus session is running."
    _pomodoro_state.active = False
    return "Focus session cancelled."


def pomodoro_action(user_message):
    msg = user_message.lower()

    pomodoro_keywords = ["focus", "pomodoro", "focus session", "focus timer", "work session"]
    if not any(kw in msg for kw in pomodoro_keywords):
        return None

    if any(w in msg for w in ["cancel", "stop", "end"]):
        return cancel_pomodoro()

    import re

    match = re.search(r"(\d+)\s*(?:minute|min)", msg)
    minutes = int(match.group(1)) if match else 25

    return start_pomodoro(minutes)


_active_timers = {}  # label -> threading.Event


def start_timer(seconds, label="Timer"):
    from voice import speak_text
    import time as _time

    cancel_event = threading.Event()

    def _fmt_duration(s):
        parts = []
        if s >= 3600:
            h = s // 3600
            parts.append(f"{h} hour{'s' if h > 1 else ''}")
            s %= 3600
        if s >= 60:
            m = s // 60
            parts.append(f"{m} minute{'s' if m > 1 else ''}")
            s %= 60
        if s:
            parts.append(f"{s} second{'s' if s > 1 else ''}")
        return " ".join(parts)

    def _run():
        _time.sleep(seconds)
        if not cancel_event.is_set():
            _active_timers.pop(label, None)
            speak_text(f"Sir, your {_fmt_duration(seconds)} timer is done.")

    t = threading.Thread(target=_run, daemon=True)
    t.start()
    _active_timers[label] = cancel_event
    return label, cancel_event


def cancel_timer(label=None):
    if label and label in _active_timers:
        _active_timers[label].set()
        _active_timers.pop(label, None)
        return True
    if _active_timers:
        last_label = list(_active_timers.keys())[-1]
        _active_timers[last_label].set()
        _active_timers.pop(last_label, None)
        return True
    return False


def timer_action(user_message):
    import re

    msg = user_message.lower()

    timer_keywords = ["timer", "set a timer", "start a timer", "countdown", "in a minute", "in an hour"]
    if not any(kw in msg for kw in timer_keywords):
        return None

    if any(w in msg for w in ["focus session", "pomodoro", "work session"]):
        return None

    if any(w in msg for w in ["cancel", "stop", "clear"]):
        return "Timer cancelled." if cancel_timer() else "No active timer to cancel."

    seconds = 0
    hours_m = re.search(r"(\d+)\s*(?:hour|hr)s?", msg)
    mins_m = re.search(r"(\d+)\s*(?:minute|min)s?", msg)
    secs_m = re.search(r"(\d+)\s*(?:second|sec)s?", msg)

    if hours_m:
        seconds += int(hours_m.group(1)) * 3600
    if mins_m:
        seconds += int(mins_m.group(1)) * 60
    if secs_m:
        seconds += int(secs_m.group(1))

    if not seconds:
        if "half an hour" in msg:
            seconds = 1800
        elif "quarter hour" in msg or "15 minutes" in msg:
            seconds = 900
        elif "a minute" in msg or "one minute" in msg:
            seconds = 60
        elif "an hour" in msg or "one hour" in msg:
            seconds = 3600

    if not seconds:
        return None

    def _fmt(s):
        parts = []
        if s >= 3600:
            h = s // 3600
            parts.append(f"{h} hour{'s' if h > 1 else ''}")
            s %= 3600
        if s >= 60:
            m = s // 60
            parts.append(f"{m} minute{'s' if m > 1 else ''}")
            s %= 60
        if s:
            parts.append(f"{s} second{'s' if s > 1 else ''}")
        return " ".join(parts)

    start_timer(seconds)
    return f"Timer set for {_fmt(seconds)}."
