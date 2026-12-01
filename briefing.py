import threading
from datetime import date

from capabilities.common import safe_groq_completion

BRIEFING_TRIGGERS = [
    "good morning", "morning iris", "morning briefing",
    "what's my day", "whats my day", "what does my day look like",
    "daily briefing", "brief me", "run me through my day",
    "what's on today", "whats on today", "what's on my schedule",
    "how's my day looking", "how does my day look",
]

_BRIEFING_EXCLUSIONS = [
    "text", "send", "saying", "tell ", "message ", "reply",
    "email", "shoot", "hit ", "remind",
]

def is_briefing_request(user_message):
    msg = user_message.lower()
    if any(excl in msg for excl in _BRIEFING_EXCLUSIONS):
        return False
    return any(t in msg for t in BRIEFING_TRIGGERS)

def generate_briefing():
    from calendar_control import get_todays_events, get_upcoming_events
    from integrations import get_reminders
    from search import search_once

    today = date.today().strftime("%A, %B %d, %Y")

    # ── Run all 5 data fetches in parallel ───────────────────────────────────
    results = {}

    def _fetch(key, fn, *args):
        try:
            results[key] = fn(*args)
        except Exception as e:
            print(f"[Briefing] {key} failed: {e}")
            results[key] = None

    threads = [
        threading.Thread(target=_fetch, args=("calendar_today",    get_todays_events)),
        threading.Thread(target=_fetch, args=("calendar_upcoming",  get_upcoming_events, 3)),
        threading.Thread(target=_fetch, args=("reminders",          get_reminders, True)),
        threading.Thread(target=_fetch, args=("weather",            search_once,
                                              f"weather today Lansing Michigan {today}",
                                              "basic", 2)),
        threading.Thread(target=_fetch, args=("news",               search_once,
                                              f"breaking news today {today} world US",
                                              "basic", 6)),
    ]

    for t in threads:
        t.start()
    for t in threads:
        t.join()

    # ── Format each result ────────────────────────────────────────────────────
    calendar_today    = results.get("calendar_today")    or "No events today"
    calendar_upcoming = results.get("calendar_upcoming") or "No upcoming events"
    reminders         = results.get("reminders")         or "No reminders"

    weather_results = results.get("weather") or []
    weather = "\n".join(
        [f"- {r['title']}: {r['content'][:200]}" for r in weather_results]
    ) if weather_results else "Weather data unavailable"

    junk_phrases = ["news bulletin", "most important stories", "here are", "newsletter",
                    "sign up", "subscribe", "click here", "read more", "full coverage"]
    news_results = results.get("news") or []
    filtered_news = [
        r for r in news_results
        if not any(p in r.get("content", "").lower()[:100] for p in junk_phrases)
        and len(r.get("content", "")) > 80
    ][:3]
    news = "\n".join(
        [f"- {r['title']}: {r['content'][:200]}" for r in filtered_news]
    ) if filtered_news else "News unavailable"

    # ── Groq formatting call ──────────────────────────────────────────────────
    prompt = f"""You are Iris — a JARVIS-tier personal AI. Deliver a morning briefing. Today is {today}.

WEATHER:
{weather}

TODAY'S CALENDAR:
{calendar_today}

NEXT 3 DAYS:
{calendar_upcoming}

PENDING REMINDERS:
{reminders}

TOP NEWS:
{news}

Rules:
- Start with a short greeting — one sentence, no hype, no "I hope you're ready to tackle the day" type filler. Just "Good morning, sir." or a dry one-liner if something notable is happening.
- Weather: one sentence. Temperature and conditions only. No fluff.
- Schedule: state what's on today plainly. If nothing, say so in one sentence and move on.
- Reminders: only mention if there are actual reminders due today. If none, skip entirely — do NOT say "there are no reminders".
- Calendar: only mention if there are actual events. If nothing on the calendar, skip entirely — do NOT say "there are no events".
- News: 2-3 items max. One sentence each. Actual events only — skip anything that sounds like a newsletter, roundup, or meta-description.
- End after the last piece of information. No sign-off, no "that's all", no "have a great day".
- No bullet points, no headers, no lists. Flowing sentences only.
- Call him "sir". Never his name.
- Total length: under 100 words. Sharp, not chatty."""

    response = safe_groq_completion(
        model="llama-3.3-70b-versatile",
        messages=[{"role": "user", "content": prompt}],
        max_tokens=700,
    )
    return response.choices[0].message.content.strip()
