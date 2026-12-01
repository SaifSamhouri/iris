import os
from tavily import TavilyClient
from dotenv import load_dotenv
from datetime import date

load_dotenv()

client = TavilyClient(api_key=os.getenv("TAVILY_API_KEY"))

# Triggers that always need a live search
SEARCH_TRIGGERS = [
    # Time-sensitive
    "today", "right now", "latest", "recent", "just happened",
    "this week", "this month", "tonight", "tomorrow", "yesterday",
    "breaking", "update", "updates", "news",

    # Status / ongoing situations
    "status", "situation", "what's going on", "what is going on",
    "whats going on", "what happened", "what's happening", "whats happening",
    "how is", "how are", "progress",

    # Events & scores
    "score", "game", "match", "who won", "did they win",
    "standings", "playoffs", "draft", "trade",

    # Sports — Lions / NFL specific
    "lions", "detroit lions", "nfl", "football", "super bowl",
    "nfl standings", "nfl draft", "nfl news", "nfl scores",
    "did the lions", "lions score", "lions game", "lions win", "lions lose",
    "offseason", "off season", "free agency", "free agent", "signed", "released",
    "drafted", "roster", "depth chart", "training camp", "preseason",

    # Weather
    "weather", "temperature", "forecast", "rain", "snow", "humidity",

    # Markets / prices
    "price", "stock", "market", "crypto", "bitcoin",

    # World events
    "war", "conflict", "attack", "election", "protest", "crisis",
    "deal", "treaty", "sanctions", "president", "government",
]

# Topics that warrant a two-pass search (recent news + full status)
DEEP_SEARCH_TOPICS = [
    "war", "conflict", "crisis", "situation", "election",
    "protest", "attack", "invasion", "negotiations", "talks",
    "deal", "sanctions", "scandal", "investigation",
]

def search_once(query, depth="advanced", max_results=5):
    """Single Tavily search. Returns list of result dicts."""
    try:
        response = client.search(
            query=query,
            search_depth=depth,
            max_results=max_results
        )
        return response.get("results", [])
    except Exception as e:
        print(f"[Search error: {e}]")
        return []

def format_results(results, char_limit=500):
    """Format results into a readable block."""
    if not results:
        return ""
    lines = []
    for r in results:
        published = r.get("published_date", "")
        date_tag = f" [{published}]" if published else ""
        content = r["content"][:char_limit]
        # Don't cut mid-sentence
        if len(r["content"]) > char_limit and ". " in content:
            content = content[:content.rfind(". ") + 1]
        lines.append(f"- {r['title']}{date_tag}: {content}")
    return "\n".join(lines)

def search(query, user_message=""):
    """
    Smart search. For complex ongoing topics, runs two passes:
    1. Latest news
    2. Current status / full overview
    """
    today = date.today().strftime("%B %d, %Y")
    msg_lower = user_message.lower() if user_message else query.lower()

    needs_deep = any(topic in msg_lower for topic in DEEP_SEARCH_TOPICS)

    if needs_deep:
        # Two-pass for complex ongoing topics — both basic for speed
        recent_query = f"{query} latest news {today}"
        recent_results = search_once(recent_query, depth="basic", max_results=4)
        status_query = f"{query} current status overview"
        status_results = search_once(status_query, depth="basic", max_results=2)

        output = ""
        if recent_results:
            output += f"LATEST NEWS (as of {today}):\n"
            output += format_results(recent_results, char_limit=500)
        if status_results:
            output += f"\n\nCURRENT STATUS:\n"
            output += format_results(status_results, char_limit=500)

        return output.strip() if output else None

    else:
        # For sports/team queries, use advanced depth for fresher data + force recency
        is_sports = any(w in query.lower() for w in ["lions", "nfl", "nba", "mlb", "nhl", "team", "season", "draft", "trade", "roster", "standings", "score", "game"])
        if is_sports:
            enhanced_query = f"{query} {today} 2026"
            results = search_once(enhanced_query, depth="advanced", max_results=5)
        else:
            enhanced_query = f"{query} {today}"
            results = search_once(enhanced_query, depth="basic", max_results=4)
        if not results:
            return None
        char_limit = 500 if is_sports else 400
        return format_results(results, char_limit=char_limit)

def extract_weather_location(user_message):
    """
    Return a location string for weather queries.
    Checks if user mentioned a specific city, otherwise defaults to Lansing.
    """
    msg = user_message.lower()

    # Explicit city mentions
    city_hints = {
        "home": "Detroit Michigan",
        "detroit": "Detroit Michigan",
        "dearborn": "Dearborn Michigan",
        "lansing": "Lansing Michigan",
        "east lansing": "East Lansing Michigan",
        "msu": "East Lansing Michigan",
        "chicago": "Chicago Illinois",
        "new york": "New York City",
        "nyc": "New York City",
        "los angeles": "Los Angeles California",
        "la ": "Los Angeles California",
        "miami": "Miami Florida",
    }
    for hint, city in city_hints.items():
        if hint in msg:
            return city

    # Default: Lansing (where MSU is)
    return "Lansing Michigan"

SEARCH_EXCLUSIONS = [
    "my calendar", "on my calendar", "my schedule", "my appointment", "my events",
    "what's today", "whats today", "today's events", "upcoming events",
    "add to calendar", "schedule a", "create an event", "set up a meeting",
    "my reminder", "my reminders", "my notes",
    "my calendar tomorrow", "schedule for tomorrow", "on my calendar tomorrow",
    "what do i have tomorrow", "calendar for tomorrow", "what's on tomorrow",
    "whats on tomorrow", "tomorrow's schedule", "tomorrows schedule",
    "coming up this week", "coming up next", "what's coming up", "whats coming up",
    "what do i have this week", "what's this week", "whats this week",
    "what do i have on", "what's on april", "what's on may", "what's on june",
    "when is my next exam", "when is my exam", "next exam", "my next exam",
    "what homework", "what's due", "whats due", "when is my final",
    # Self-referential — questions about Iris herself, never need a web search
    "how many lines", "lines of code", "how are you built", "how were you built",
    "what are you made", "how were you made", "how are you programmed",
    "how are you running", "how many files", "how big are you",
    "who are you", "what are you", "how do you work", "how are you designed",
    "what can you do", "what do you know", "how were you created",
    "tell me about yourself", "about yourself",
]

def should_search(message):
    message_lower = message.lower()
    if any(excl in message_lower for excl in SEARCH_EXCLUSIONS):
        return False
    return any(trigger in message_lower for trigger in SEARCH_TRIGGERS)
