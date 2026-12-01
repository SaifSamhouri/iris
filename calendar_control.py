"""
calendar_control.py — reads events via Google Calendar API + AppleScript for personal calendars.
No Calendar.app launch, no blocking syncs, instant queries.
"""
import os
import re
import json
import subprocess
import threading
import time as _time
from datetime import datetime, timedelta, date as _date, timezone
from dotenv import load_dotenv

from capabilities.common import safe_groq_completion

load_dotenv()

# Google Calendar to read ("primary" = the signed-in account's main calendar)
_GOOGLE_CALENDAR_ID = os.getenv("GOOGLE_CALENDAR_ID", "primary")

_gcal_auth_logged = False

# ── Simple in-memory cache (5-minute TTL) ─────────────────────────────────────
_cache = {}
_CACHE_TTL = 300

def _cache_get(key):
    if key in _cache:
        val, expiry = _cache[key]
        if _time.time() < expiry:
            return val
        del _cache[key]
    return None

def _cache_set(key, val):
    _cache[key] = (val, _time.time() + _CACHE_TTL)

# ── Google Calendar API ───────────────────────────────────────────────────────
# Noise: skip these from the school calendar
_SKIP_SUFFIXES = ("Availability Ends", "NOT GRADED SUPPLEMENTAL MATERIAL ONLY")
_SKIP_CONTAINS = ("NOT GRADED SUPPLEMENTAL MATERIAL ONLY",)

def _skip_event(title):
    for s in _SKIP_SUFFIXES:
        if title.endswith(s):
            return True
    for s in _SKIP_CONTAINS:
        if s in title:
            return True
    return False

def _google_events(start_dt, end_dt, max_results=100):
    """
    Fetch events from Google Calendar (primary + school) via REST API.
    start_dt / end_dt are date objects. Returns list of dicts:
      {title, date (date obj), all_day, time_str (HH:MM AM/PM or None)}
    """
    global _gcal_auth_logged
    try:
        from oauth_manager import google_headers, google_refresh
        google_refresh()
        headers = google_headers()
    except Exception as e:
        if not _gcal_auth_logged:
            print(f"[GCal] Auth error: {e}")
            _gcal_auth_logged = True
        return []

    import requests as _req

    tz = timezone.utc
    time_min = datetime(start_dt.year, start_dt.month, start_dt.day, tzinfo=tz).isoformat()
    time_max = datetime(end_dt.year, end_dt.month, end_dt.day, 23, 59, 59, tzinfo=tz).isoformat()

    params = {
        'timeMin': time_min,
        'timeMax': time_max,
        'singleEvents': True,
        'orderBy': 'startTime',
        'maxResults': max_results,
    }

    events = []
    for cal_id in [_GOOGLE_CALENDAR_ID]:
        try:
            resp = _req.get(
                f'https://www.googleapis.com/calendar/v3/calendars/{cal_id}/events',
                headers=headers, params=params, timeout=10
            )
            if resp.status_code != 200:
                print(f"[GCal] {cal_id} returned {resp.status_code}")
                continue
            for item in resp.json().get('items', []):
                title = item.get('summary', '').strip()
                if not title or _skip_event(title):
                    continue
                start = item.get('start', {})
                if 'date' in start:
                    # All-day event
                    d = datetime.strptime(start['date'], '%Y-%m-%d').date()
                    events.append({'title': title, 'date': d, 'all_day': True, 'time_str': None})
                elif 'dateTime' in start:
                    dt = datetime.fromisoformat(start['dateTime'])
                    d = dt.date()
                    t = dt.strftime('%-I:%M %p')
                    events.append({'title': title, 'date': d, 'all_day': False, 'time_str': t})
        except Exception as e:
            print(f"[GCal] Error fetching {cal_id}: {e}")

    events.sort(key=lambda x: (x['date'], x['time_str'] or ''))
    return events

# ── AppleScript for personal calendars (Home, Work, US Holidays) ──────────────
_PERSONAL_CALENDARS = [
    c.strip()
    for c in os.getenv("IRIS_APPLE_CALENDARS", "Home,Work,US Holidays").split(",")
    if c.strip()
]

def _run_applescript(script, timeout=30):
    import tempfile
    fname = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', suffix='.applescript', delete=False) as f:
            f.write(script)
            fname = f.name
        result = subprocess.run(['osascript', fname], capture_output=True, text=True, timeout=timeout)
        if result.returncode != 0 and result.stderr:
            err = result.stderr.strip()
            # Suppress error -600 "Application isn't running" — Google Calendar API handles the fallback
            if "(-600)" not in err:
                print(f"[AppleScript error] {err[:150]}")
        return result.stdout.strip()
    except Exception as e:
        return f"Error: {e}"
    finally:
        if fname:
            try: os.unlink(fname)
            except: pass

def _personal_events(start_dt, end_dt):
    """
    Fetch personal calendar events via AppleScript (Home/Work/US Holidays only).
    Returns list of dicts: {title, date, all_day, time_str}
    """
    sy, sm, sd = start_dt.year, start_dt.month, start_dt.day
    ey, em, ed = end_dt.year, end_dt.month, end_dt.day

    cal_blocks = ""
    for cal in _PERSONAL_CALENDARS:
        cal_blocks += f'''
    try
        tell calendar "{cal}"
            repeat with e in (events whose start date >= rangeStart and start date <= rangeEnd)
                try
                    set isAllDay to allday event of e
                on error
                    set isAllDay to false
                end try
                try
                    set eStart to start date of e
                    set yr to year of eStart as integer
                    set mo to month of eStart as integer
                    set dy to day of eStart as integer
                    if isAllDay then
                        set output to output & summary of e & "|" & yr & "|" & mo & "|" & dy & "|1|\\n"
                    else
                        set output to output & summary of e & "|" & yr & "|" & mo & "|" & dy & "|0|" & time string of eStart & "\\n"
                    end if
                end try
            end repeat
        end tell
    end try'''

    script = f'''
tell application "Calendar"
    set rangeStart to current date
    set year of rangeStart to {sy}
    set month of rangeStart to {sm}
    set day of rangeStart to {sd}
    set hours of rangeStart to 0
    set minutes of rangeStart to 0
    set seconds of rangeStart to 0
    set rangeEnd to current date
    set year of rangeEnd to {ey}
    set month of rangeEnd to {em}
    set day of rangeEnd to {ed}
    set hours of rangeEnd to 23
    set minutes of rangeEnd to 59
    set seconds of rangeEnd to 59
    set output to ""
    {cal_blocks}
    return output
end tell
'''
    raw = _run_applescript(script, timeout=15)
    if not raw or raw.startswith("Error:"):
        return []

    events = []
    for line in raw.strip().split('\n'):
        if '|' not in line:
            continue
        parts = line.split('|')
        if len(parts) < 5:
            continue
        try:
            title = parts[0].strip()
            yr, mo, dy = int(parts[1]), int(parts[2]), int(parts[3])
            is_all_day = parts[4].strip() == '1'
            time_raw = parts[5].strip() if len(parts) > 5 else ''
            # Clean seconds from time: "3:00:00 AM" → "3:00 AM"
            time_clean = re.sub(r'(\d+:\d+):\d{2} ([AP]M)', r'\1 \2', time_raw).strip() if time_raw else None
            if title:
                events.append({'title': title, 'date': _date(yr, mo, dy),
                                'all_day': is_all_day, 'time_str': time_clean})
        except (ValueError, IndexError):
            pass

    events.sort(key=lambda x: (x['date'], x['time_str'] or ''))
    return events

# ── Combined event fetch ──────────────────────────────────────────────────────
def _get_events(start_dt, end_dt, keyword=None):
    """
    Fetch all events (personal + Google) in date range, merge, deduplicate, sort.
    Runs both sources in parallel — total time = max(google, personal), not sum.
    """
    google_result, personal_result = [], []

    def _fetch_google():
        nonlocal google_result
        google_result = _google_events(start_dt, end_dt)

    def _fetch_personal():
        nonlocal personal_result
        personal_result = _personal_events(start_dt, end_dt)

    t_google = threading.Thread(target=_fetch_google)
    t_personal = threading.Thread(target=_fetch_personal)
    t_google.start()
    t_personal.start()
    t_google.join()
    t_personal.join()

    google, personal = google_result, personal_result

    # Deduplicate by title (personal and Google may both have holiday entries)
    seen = set()
    merged = []
    for e in personal + google:
        key = (e['title'].lower(), e['date'])
        if key not in seen:
            seen.add(key)
            if keyword is None or keyword.lower() in e['title'].lower():
                merged.append(e)

    merged.sort(key=lambda x: (x['date'], x['time_str'] or ''))
    return merged

def _fmt_events_brief(events, no_events_msg="No events"):
    """Format as brief spoken string: 'EventA (all day), EventB at 3:00 PM'"""
    if not events:
        return no_events_msg
    parts = []
    for e in events:
        if e['all_day']:
            parts.append(f"{e['title']} (all day)")
        else:
            parts.append(f"{e['title']} at {e['time_str']}")
    return ", ".join(parts)

def _fmt_events_list(events, no_events_msg="No events found"):
    """Format as multi-line list with dates: 'Event on M/D/YYYY at H:MM AM'"""
    if not events:
        return no_events_msg
    lines = []
    for e in events:
        date_str = f"{e['date'].month}/{e['date'].day}/{e['date'].year}"
        if e['all_day']:
            lines.append(f"{e['title']} (all day) on {date_str}")
        else:
            lines.append(f"{e['title']} on {date_str} at {e['time_str']}")
    return "\n".join(lines)

# ── Public query functions ────────────────────────────────────────────────────
def get_todays_events():
    cached = _cache_get("today")
    if cached is not None:
        return cached
    today = _date.today()
    events = _get_events(today, today)
    result = _fmt_events_brief(events, "No events today")
    _cache_set("today", result)
    return result

def get_tomorrows_events():
    cached = _cache_get("tomorrow")
    if cached is not None:
        return cached
    tomorrow = _date.today() + timedelta(days=1)
    events = _get_events(tomorrow, tomorrow)
    result = _fmt_events_brief(events, "No events tomorrow")
    _cache_set("tomorrow", result)
    return result

def get_upcoming_events(days=7):
    key = f"upcoming_{days}"
    cached = _cache_get(key)
    if cached is not None:
        return cached
    today = _date.today()
    end = today + timedelta(days=days)
    events = _get_events(today, end)
    result = _fmt_events_list(events, f"No upcoming events in the next {days} days")
    _cache_set(key, result)
    return result

def get_next_event():
    cached = _cache_get("next")
    if cached is not None:
        return cached
    today = _date.today()
    end = today + timedelta(days=90)
    events = _get_events(today, end)
    if not events:
        result = "No upcoming events"
    else:
        e = events[0]
        date_str = f"{e['date'].month}/{e['date'].day}/{e['date'].year}"
        if e['all_day']:
            result = f"{e['title']} (all day) on {date_str}"
        else:
            result = f"{e['title']} at {e['time_str']} on {date_str}"
    _cache_set("next", result)
    return result

def get_events_in_range(start_dt, end_dt, keyword=None):
    events = _get_events(start_dt, end_dt, keyword=keyword)
    if not events and keyword:
        return f"No events matching '{keyword}' found"
    return _fmt_events_list(events)

def parse_calendar_intent(user_message):
    """Use Groq to parse natural language date intent → {start_date, end_date, keyword}."""
    now = datetime.now()
    today_str = now.strftime("%Y-%m-%d")
    tomorrow_str = (now + timedelta(days=1)).strftime("%Y-%m-%d")

    prompt = f"""Parse the date/time intent from this calendar query. Return ONLY a JSON object.

Today is {now.strftime("%A, %B %d, %Y")} ({today_str}).

Message: "{user_message}"

Rules:
- "today" → start = end = {today_str}
- "tomorrow" → start = end = {tomorrow_str}
- "this week" / "next few days" → start = today, end = 7 days out
- "next week" → start = next Monday, end = next Sunday
- "April 27" / "April 27th" / "the 27th" → that date this year
- "a week from now" / "in a week" → start = end = 7 days from today
- "next [month]" → first to last day of that month
- "next exam" / "when is my exam" → start = today, end = 60 days out, keyword = "exam"
- "final exam" / "finals" → start = today, end = 60 days out, keyword = "final"
- "homework" / "hw due" / "what's due" → start = today, end = 30 days out, keyword = "due"
- "project" → start = today, end = 60 days out, keyword = "project"
- "quiz" → start = today, end = 30 days out, keyword = "quiz"
- "assignment" → start = today, end = 30 days out, keyword = "assignment"
- "midterm" → start = today, end = 30 days out, keyword = "midterm"
- For single specific date: start_date = end_date

Respond ONLY with valid JSON, no explanation:
{{"start_date": "YYYY-MM-DD", "end_date": "YYYY-MM-DD", "keyword": null}}"""

    try:
        response = safe_groq_completion(
            model="llama-3.1-8b-instant",
            messages=[{"role": "user", "content": prompt}],
            max_tokens=100,
        )
        content = response.choices[0].message.content.strip()
        if "```" in content:
            content = content.split("```")[1]
            if content.startswith("json"):
                content = content[4:]
        return json.loads(content.strip().strip("`"))
    except Exception as e:
        print(f"[Calendar intent parse error: {e}]")
        return None

# ── Add / Delete events ───────────────────────────────────────────────────────
def add_event(title, date_str, duration_minutes=60, calendar="Home"):
    safe_title = title.replace('"', '\\"')
    from datetime import datetime as dt
    for fmt in ["%B %d, %Y %I:%M %p", "%B %d, %Y %H:%M", "%m/%d/%Y %I:%M %p"]:
        try:
            event_dt = dt.strptime(date_str.strip(), fmt)
            break
        except ValueError:
            continue
    else:
        print(f"[Calendar] Could not parse date: {date_str}")
        return None

    month, day, year = event_dt.month, event_dt.day, event_dt.year
    hour, minute = event_dt.hour, event_dt.minute

    script = f'''
tell application "Calendar"
    tell calendar "{calendar}"
        set eventStart to current date
        set year of eventStart to {year}
        set month of eventStart to {month}
        set day of eventStart to {day}
        set hours of eventStart to {hour}
        set minutes of eventStart to {minute}
        set seconds of eventStart to 0
        set eventEnd to eventStart + ({duration_minutes} * minutes)
        set newEvent to make new event with properties {{summary:"{safe_title}", start date:eventStart, end date:eventEnd}}
        return "created"
    end tell
end tell
'''
    result = _run_applescript(script, timeout=30)
    _cache.clear()
    if result and "created" in result:
        return f"Added '{title}' to your calendar for {event_dt.strftime('%I:%M %p on %B %d')}."
    print(f"[Calendar] AppleScript result: {result}")
    return None

def delete_event(title):
    safe_title = title.replace('"', '\\"')
    script = f'''
tell application "Calendar"
    set theEvents to (fetch events from (current date) to (current date) + (365 * 24 * 60 * 60))
    repeat with e in theEvents
        if summary of e contains "{safe_title}" then
            delete e
            return "Deleted"
        end if
    end repeat
    return "Event not found"
end tell
'''
    result = _run_applescript(script)
    _cache.clear()
    return result

def parse_event_from_message(user_message):
    now = datetime.now()
    tomorrow = now + timedelta(days=1)
    prompt = f"""Extract calendar event details from this message.
Today is {now.strftime("%A, %B %d, %Y")}. Tomorrow is {tomorrow.strftime("%A, %B %d, %Y")}.
Message: "{user_message}"
Respond with ONLY a JSON object:
{{"title": "event title or null", "date": "Month DD, YYYY or null", "time": "H:MM AM/PM or null", "duration_minutes": 60, "calendar": "Home or Work"}}
Rules:
- date must be in full format like "April 10, 2026"
- time must be like "3:00 PM" or "9:30 AM". If no time mentioned, set null.
- "tomorrow" = {tomorrow.strftime("%B %d, %Y")}
- If title or date cannot be determined, set to null
"""
    response = safe_groq_completion(
        model="llama-3.1-8b-instant",
        messages=[{"role": "user", "content": prompt}],
        max_tokens=200,
    )
    content = response.choices[0].message.content.strip()
    if "```" in content:
        content = content.split("```")[1]
        if content.startswith("json"):
            content = content[4:]
    return json.loads(content.strip().strip("`"))

# ── Main router ───────────────────────────────────────────────────────────────
def calendar_action(user_message):
    msg = user_message.lower()

    _CALENDAR_WORDS = [
        "calendar", "event", "schedule", "appointment", "meeting",
        "today", "upcoming", "next event", "add", "remind",
        "exam", "homework", "hw", "due", "class", "project", "assignment",
        "quiz", "finals", "midterm", "what do i have", "what's on",
        "coming up", "this week", "next week", "week from", "what's due",
        "whats due", "when is my", "when's my", "do i have",
    ]
    if not any(word in msg for word in _CALENDAR_WORDS):
        return None

    # Read — simple fast paths (checked BEFORE write operations so "schedule for
    # tomorrow" / "do i have anything on my schedule" never hits the create branch)
    if "today" in msg and "tomorrow" not in msg:
        return get_todays_events()
    if "tomorrow" in msg:
        return get_tomorrows_events()
    if "upcoming" in msg or "next few days" in msg or "this week" in msg:
        return get_upcoming_events(7)
    if "next event" in msg or "what's next" in msg:
        return get_next_event()

    # Write operations
    if any(w in msg for w in ["delete", "remove", "cancel"]) and not any(w in msg for w in ["add", "create", "schedule"]):
        words = msg
        for w in ["delete", "remove", "cancel", "event", "the", "my"]:
            words = words.replace(w, "")
        return delete_event(words.strip())

    # "schedule" as a noun ("my schedule", "schedule for X") must not trigger creation
    _read_signals = ["my schedule", "do i have", "what do i have", "schedule for", "on my schedule", "what's on"]
    if any(w in msg for w in ["add", "create", "schedule", "set up", "put", "book"]) and not any(s in msg for s in _read_signals):
        try:
            event = parse_event_from_message(user_message)
            if not event.get("title") or not event.get("date"):
                return "NEEDS_EVENT_DETAILS"
            time_part = event.get("time") or "12:00 PM"
            date_str = f"{event['date']} {time_part}"
            result = add_event(
                title=event["title"], date_str=date_str,
                duration_minutes=event.get("duration_minutes", 60),
                calendar=event.get("calendar", "Home")
            )
            return result if result else "CALENDAR_FAILED"
        except Exception as e:
            print(f"[Calendar parse error: {e}]")
            return "NEEDS_EVENT_DETAILS"

    # Flexible date/keyword query
    _flex_hints = [
        "when", "what do i have", "what's on", "show me",
        "april", "may", "june", "july", "august", "september",
        "october", "november", "december", "january", "february", "march",
        "week from", "month", "exam", "homework", "hw", "due",
        "project", "assignment", "finals", "midterm", "quiz", "class",
    ]
    if any(hint in msg for hint in _flex_hints):
        intent = parse_calendar_intent(user_message)
        if intent and intent.get("start_date"):
            try:
                start_dt = datetime.strptime(intent["start_date"], "%Y-%m-%d").date()
                end_dt = datetime.strptime(intent["end_date"], "%Y-%m-%d").date()
                return get_events_in_range(start_dt, end_dt, intent.get("keyword"))
            except Exception as e:
                print(f"[Calendar range query error: {e}]")

    return None
