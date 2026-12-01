"""
Proactive alert system — runs in background, speaks up without being asked.
JARVIS-style: time-aware, context-aware, never intrusive but always present.
"""

import subprocess
import threading
import time
import re as _re
import os
import logging
from datetime import datetime, timedelta, date
from dotenv import load_dotenv
from dataclasses import dataclass, field
from typing import Optional

from daily_context import get_today_intentions
from task_manager import TASK_MANAGER
from session_tracker import is_coding_session, get_app_duration, get_current_app

logger = logging.getLogger("iris.proactive")

load_dotenv()

# Check intervals (seconds)
BREAK_CHECK_INTERVAL     = 1800  # every 30 min — long coding session break nudge
CALENDAR_CHECK_INTERVAL  = 60    # every minute — 15 min / 5 min event alerts
DEADLINE_CHECK_INTERVAL  = 3600  # every hour — exam / homework deadline warnings
SPORTS_CHECK_INTERVAL    = 600   # every 10 min during NFL season
TIME_CHECK_INTERVAL      = 300   # every 5 min — morning greeting, late-night check
IDLE_CHECK_INTERVAL      = 1800  # every 30 min — idle check-in
BATTERY_CHECK_INTERVAL   = 120   # every 2 min — low battery warning
REMINDER_CHECK_INTERVAL  = 60    # every minute — reminders due soon

_alerted_events = set()  # tracks alerts already fired (prevents duplicates)

_reminder_raw_cache: dict = {"output": None, "expiry": 0.0}
_REMINDER_CACHE_TTL = 300
_reminder_check_running = False


@dataclass
class _ProactiveState:
    last_spoken_time: float = field(default_factory=time.time)
    session_start: float = field(default_factory=time.time)
    greeted_today: bool = False
    greeted_date: Optional[date] = None
    late_night_alerted: bool = False
    game_alerted: bool = False
    battery_alerted_20: bool = False
    battery_alerted_10: bool = False
    last_sports_score: Optional[str] = None


_state = _ProactiveState()

# ── Local event cache (5-min TTL) ────────────────────────────────────────────
_gcal_cache      = {}
_GCAL_CACHE_TTL  = 300

def _get_gcal_cached(start_dt, end_dt):
    """Fetch Google Calendar events with local 5-min cache to avoid hammering the API."""
    cache_key = f"{start_dt}_{end_dt}"
    if cache_key in _gcal_cache:
        val, expiry = _gcal_cache[cache_key]
        if time.time() < expiry:
            return val
    from calendar_control import _google_events
    events = _google_events(start_dt, end_dt)
    _gcal_cache[cache_key] = (events, time.time() + _GCAL_CACHE_TTL)
    return events

def _parse_event_dt(event):
    """Parse an event dict into a datetime, or None if all-day / unparseable."""
    if event['all_day'] or not event['time_str']:
        return None
    try:
        t = datetime.strptime(event['time_str'], '%I:%M %p')
        d = event['date']
        return datetime(d.year, d.month, d.day, t.hour, t.minute)
    except Exception:
        return None


def _speak(text):
    from voice import speak_text
    speak_text(text)
    _state.last_spoken_time = time.time()

def _reset_daily_flags():
    today = date.today()
    if _state.greeted_date != today:
        _state.greeted_date = today
        _state.greeted_today = False
        _state.late_night_alerted = False
        _state.game_alerted = False
        _state.battery_alerted_20 = False
        _state.battery_alerted_10 = False
        # Flush event alert cache daily so recurring events get re-alerted
        _gcal_cache.clear()


# ─────────────────────────────────────────
# TIME AWARENESS
# ─────────────────────────────────────────

def _check_time_awareness():
    now  = datetime.now()
    hour = now.hour

    # Morning greeting — first time Iris speaks after 6 am
    if 6 <= hour < 11 and not _state.greeted_today:
        _state.greeted_today = True
        base = "Good morning, sir." if hour < 9 else "Morning, sir."

        # Add first event of the day if there is one
        try:
            today    = date.today()
            tomorrow = today + timedelta(days=1)
            events   = _get_gcal_cached(today, tomorrow)
            timed    = [e for e in events if e['date'] == today and not e['all_day'] and e.get('time_str')]
            if timed:
                first = timed[0]
                base += f" First up is {first['title']} at {first['time_str']}."
            else:
                base += " Nothing scheduled today."
        except Exception:
            pass

        _speak(base)
        return

    # Late-night check-in — once per night after midnight
    if 0 <= hour < 4 and not _state.late_night_alerted:
        session_hours = (time.time() - _state.session_start) / 3600
        if session_hours >= 2:
            _state.late_night_alerted = True
            _speak(f"It's past midnight, sir. You've been at this for {int(session_hours)} hours.")
        return

    # 2 am hard cutoff
    if hour == 2 and now.minute < 5 and not _state.late_night_alerted:
        _state.late_night_alerted = True
        _speak("Sir, it's 2 am.")


# ─────────────────────────────────────────
# CALENDAR ALERTS  (15 min / 5 min before)
# ─────────────────────────────────────────

def _check_calendar():
    """Alert 15 and 5 minutes before upcoming timed events from Google Calendar."""
    try:
        today    = date.today()
        tomorrow = today + timedelta(days=1)
        events   = _get_gcal_cached(today, tomorrow)
        now      = datetime.now()

        for event in events:
            event_dt = _parse_event_dt(event)
            if event_dt is None:
                continue

            minutes_until = (event_dt - now).total_seconds() / 60

            for warn_min in [15, 5]:
                alert_key = f"{event['title']}_{event['date']}_{warn_min}"
                if abs(minutes_until - warn_min) < 1 and alert_key not in _alerted_events:
                    _alerted_events.add(alert_key)
                    if warn_min == 15:
                        _speak(f"Sir, {event['title']} is in 15 minutes.")
                    else:
                        _speak(f"{event['title']} in 5 minutes, sir.")
                    break

    except Exception as e:
        logger.warning("Proactive calendar error: %s", e)


# ─────────────────────────────────────────
# DEADLINE WARNINGS
# ─────────────────────────────────────────

def _check_deadlines():
    """
    Proactively warn about upcoming exams and due dates — spoken without being asked.
    - Exams / finals: alert when 3, 2, and 1 day out
    - Homework / assignments due: alert 1 day out
    """
    try:
        today         = date.today()
        three_days    = today + timedelta(days=3)
        events        = _get_gcal_cached(today, three_days)
        today_str     = today.isoformat()

        for event in events:
            title       = event['title']
            event_date  = event['date']
            days_until  = (event_date - today).days

            # Skip today's events — handled by _check_calendar's 15/5 min alerts
            if days_until <= 0:
                continue

            alert_key = f"deadline_{title}_{today_str}"
            if alert_key in _alerted_events:
                continue

            title_lower = title.lower()
            is_exam = any(w in title_lower for w in ['exam', 'final', 'midterm', 'test'])
            is_due  = any(w in title_lower for w in ['due', 'assignment', 'quiz', 'homework', 'hw'])

            if is_exam and 1 <= days_until <= 3:
                _alerted_events.add(alert_key)
                if days_until == 1:
                    _speak(f"Sir, {title} is tomorrow.")
                else:
                    _speak(f"Heads up — {title} is in {days_until} days, sir.")

            elif is_due and days_until == 1:
                _alerted_events.add(alert_key)
                _speak(f"Sir, {title} is due tomorrow.")

    except Exception as e:
        logger.warning("Proactive deadline error: %s", e)


# ─────────────────────────────────────────
# BATTERY MONITORING
# ─────────────────────────────────────────

def _check_battery():
    """Warn when battery hits 20% or 10% while on battery power."""
    try:
        result = subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True)
        raw = result.stdout
        pct_m = _re.search(r'(\d+)%', raw)
        if not pct_m:
            return

        pct = int(pct_m.group(1))
        charging = "charging" in raw.lower() and "discharging" not in raw.lower()

        if charging or pct == 100:
            # Reset alerts when plugged in so they fire again next time battery drains
            _state.battery_alerted_20 = False
            _state.battery_alerted_10 = False
            return

        if pct <= 10 and not _state.battery_alerted_10:
            _state.battery_alerted_10 = True
            _state.battery_alerted_20 = True
            _speak(f"Sir, battery is at {pct}%. Plug in.")
        elif pct <= 20 and not _state.battery_alerted_20:
            _state.battery_alerted_20 = True
            time_m = _re.search(r'(\d+:\d+) remaining', raw)
            suffix = f" About {time_m.group(1)} left." if time_m else ""
            _speak(f"Battery at {pct}%, sir.{suffix}")

    except Exception as e:
        logger.warning("Proactive battery error: %s", e)


# ─────────────────────────────────────────
# REMINDER-DUE ALERTS
# ─────────────────────────────────────────

def _check_reminders():
    """Speak when a Reminders item is due in the next 10 minutes."""
    global _reminder_check_running, _reminder_raw_cache
    _reminder_check_running = True
    try:
        script = '''
        tell application "Reminders"
            set output to ""
            set rightNow to current date
            set cutoff to rightNow + 600
            try
                set dueReminders to (reminders whose completed is false and due date >= rightNow and due date <= cutoff)
                repeat with r in dueReminders
                    set output to output & name of r & "\n"
                end repeat
            end try
            return output
        end tell
        '''
        now_ts = time.time()
        if now_ts < _reminder_raw_cache["expiry"] and _reminder_raw_cache["output"] is not None:
            raw = _reminder_raw_cache["output"]
        else:
            result = subprocess.run(
                ["osascript", "-e", script],
                capture_output=True, text=True, timeout=10
            )
            raw = result.stdout.strip()
            _reminder_raw_cache["output"] = raw
            _reminder_raw_cache["expiry"] = now_ts + _REMINDER_CACHE_TTL

        if not raw:
            return

        today_str = date.today().isoformat()
        for line in raw.split("\n"):
            title = line.strip()
            if not title:
                continue
            alert_key = f"reminder_due_{title}_{today_str}"
            if alert_key not in _alerted_events:
                _alerted_events.add(alert_key)
                _speak(f"Sir, reminder: {title}.")

    except Exception as e:
        logger.warning("Proactive reminder error: %s", e)
    finally:
        _reminder_check_running = False


# ─────────────────────────────────────────
# IDLE DETECTION
# ─────────────────────────────────────────

def _check_idle():
    """If Iris hasn't spoken in 45+ minutes, check if something's coming up soon."""
    now_ts       = time.time()
    minutes_idle = (now_ts - _state.last_spoken_time) / 60
    hour         = datetime.now().hour

    if minutes_idle < 45 or not (8 <= hour < 22):
        return

    try:
        today    = date.today()
        tomorrow = today + timedelta(days=1)
        events   = _get_gcal_cached(today, tomorrow)

        now_dt    = datetime.now()
        lookahead = now_dt + timedelta(hours=1)

        for event in events:
            event_dt = _parse_event_dt(event)
            if event_dt is None:
                continue
            if now_dt < event_dt <= lookahead:
                mins = int((event_dt - now_dt).total_seconds() / 60)
                _speak(f"Whenever you're ready, sir — {event['title']} is in {mins} minutes.")
                return

    except Exception as e:
        logger.warning("Proactive idle error: %s", e)


# ─────────────────────────────────────────
# SPORTS  (Lions / NFL game day)
# ─────────────────────────────────────────

def _is_nfl_season():
    month = datetime.now().month
    return month >= 9 or month <= 2

def _check_sports():
    if not _is_nfl_season():
        return

    try:
        from search import search_once
        today_str = date.today().strftime("%B %d, %Y")

        # Check if Lions play today
        game_results = search_once(
            f"Detroit Lions game today {today_str} kickoff time",
            depth="advanced", max_results=2
        )
        if game_results and not _state.game_alerted:
            for r in game_results:
                content = r.get("content", "").lower()
                if any(w in content for w in ["kickoff", "game time", "today"]):
                    _state.game_alerted = True
                    _speak(f"Sir, the Lions have a game today. {r['title']}.")
                    break

        # Check live score
        score_results = search_once(
            f"Detroit Lions score {today_str}",
            depth="advanced", max_results=2
        )
        if not score_results:
            return

        for r in score_results:
            content = r.get("content", "")[:300]
            title   = r.get("title", "")
            score_kw = ["score", "lead", "winning", "losing", "final", "quarter", "half", "touchdown"]
            if not any(kw in content.lower() or kw in title.lower() for kw in score_kw):
                continue
            snippet = f"{title}: {content[:150]}"
            if snippet != _state.last_sports_score:
                _state.last_sports_score = snippet
                _speak(f"Lions update, sir — {title}.")
            break

    except Exception as e:
        logger.warning("Proactive sports error: %s", e)

# ─────────────────────────────────────────
# CODING BREAK NUDGE
# ─────────────────────────────────────────

_BREAK_THRESHOLD_HOURS = 3.0   # hours in a coding app before nudging
_break_alerted_at: float = 0.0  # timestamp of last break alert

def _check_break():
    """Nudge when coding session exceeds 3 hours without a break."""
    global _break_alerted_at
    if not is_coding_session():
        return
    hours = get_app_duration() / 3600
    if hours < _BREAK_THRESHOLD_HOURS:
        return
    # Don't alert more than once per hour
    if time.time() - _break_alerted_at < 3600:
        return
    _break_alerted_at = time.time()
    app = get_current_app()
    h = int(hours)
    m = int((hours - h) * 60)
    duration_str = f"{h}h {m}m" if m else f"{h} hour{'s' if h != 1 else ''}"
    _speak(f"Sir, you've been in {app} for {duration_str}. Might be worth a quick break.")


# ─────────────────────────────────────────
# BACKGROUND LOOP
# ─────────────────────────────────────────

def _run_loop(stop_event):
    _now = time.time()
    last_calendar  = 0
    last_deadline  = _now   # don't fire deadline warnings immediately on boot
    last_sports    = 0
    last_time      = _now   # startup_greeting handles the first time-aware message
    last_idle      = _now   # don't idle-check immediately on boot
    last_battery   = _now   # startup_greeting already mentioned battery
    last_reminder  = 0
    last_break     = _now

    while not stop_event.is_set():
        now = time.time()
        _reset_daily_flags()

        if now - last_time >= TIME_CHECK_INTERVAL:
            _check_time_awareness()
            last_time = now

        if now - last_calendar >= CALENDAR_CHECK_INTERVAL:
            _check_calendar()
            last_calendar = now

        if now - last_reminder >= REMINDER_CHECK_INTERVAL and not _reminder_check_running:
            threading.Thread(target=_check_reminders, daemon=True).start()
            last_reminder = now

        if now - last_battery >= BATTERY_CHECK_INTERVAL:
            _check_battery()
            last_battery = now

        if now - last_deadline >= DEADLINE_CHECK_INTERVAL:
            _check_deadlines()
            last_deadline = now

        if now - last_sports >= SPORTS_CHECK_INTERVAL:
            _check_sports()
            last_sports = now

        if now - last_idle >= IDLE_CHECK_INTERVAL:
            _check_idle()
            last_idle = now

        if now - last_break >= BREAK_CHECK_INTERVAL:
            _check_break()
            last_break = now

        stop_event.wait(10)


def startup_greeting():
    """
    Speak a brief greeting on boot: time-aware opener + current time + weather.
    Nothing else.
    """
    now = datetime.now()
    hour = now.hour

    if hour < 12:
        opener = "Good morning."
        _state.greeted_today = True
        _state.greeted_date = date.today()
    elif hour < 18:
        opener = "Good afternoon."
    elif hour <= 21:
        opener = "Good evening."
    else:
        opener = "Online."

    time_str = now.strftime("%-I:%M %p").lower()

    weather_str = ""
    try:
        import urllib.request
        with urllib.request.urlopen(
            "https://wttr.in/Lansing+Michigan?format=%C+%t", timeout=3
        ) as resp:
            raw = resp.read().decode().strip()
            # wttr returns e.g. "Partly cloudy +65°F" — clean up the degree symbol
            weather_str = raw.replace("+", "").replace("°F", " degrees").strip()
    except Exception:
        pass

    parts = [opener, f"It's {time_str}."]
    if weather_str:
        parts.append(f"Currently {weather_str} outside.")

    _speak(" ".join(parts))


def start_proactive():
    started = TASK_MANAGER.start_loop("proactive", _run_loop)
    if not started:
        return
    _state.session_start = time.time()
    logger.info("Proactive alerts active")

def stop_proactive():
    TASK_MANAGER.stop_task("proactive")
