import json
import re

from capabilities.common import parse_llm_json, run_applescript, safe_groq_completion


_KNOWN_SITE_URLS = {
    "youtube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "gmail": "https://mail.google.com",
    "my email": "https://mail.google.com",
    "my inbox": "https://mail.google.com",
    "google docs": "https://docs.google.com",
    "docs": "https://docs.google.com",
    "google drive": "https://drive.google.com",
    "drive": "https://drive.google.com",
    "reddit": "https://www.reddit.com",
    "github": "https://github.com",
    "gitlab": "https://gitlab.com",
    "stackoverflow": "https://stackoverflow.com",
    "stack overflow": "https://stackoverflow.com",
    "wikipedia": "https://www.wikipedia.org",
    "amazon": "https://www.amazon.com",
    "netflix": "https://www.netflix.com",
    "hulu": "https://www.hulu.com",
    "facebook": "https://www.facebook.com",
    "instagram": "https://www.instagram.com",
    "linkedin": "https://www.linkedin.com",
    "twitter": "https://x.com",
    "x": "https://x.com",
    "tiktok": "https://www.tiktok.com",
    "twitch": "https://www.twitch.tv",
    "chatgpt": "https://chatgpt.com",
    "claude": "https://claude.ai",
    "perplexity": "https://www.perplexity.ai",
    "figma": "https://www.figma.com",
    "notion": "https://www.notion.so",
    "leetcode": "https://leetcode.com",
    # MSU
    "d2l": "https://d2l.msu.edu",
    "msu d2l": "https://d2l.msu.edu",
    "d2l msu": "https://d2l.msu.edu",
    "my d2l": "https://d2l.msu.edu",
    "msu email": "https://mail.msu.edu",
    "msu": "https://msu.edu",
    "spartan mail": "https://mail.msu.edu",
    # Misc educational/productivity
    "canvas": "https://canvas.instructure.com",
    "blackboard": "https://blackboard.com",
    "chegg": "https://www.chegg.com",
    "coursera": "https://www.coursera.org",
    "khan academy": "https://www.khanacademy.org",
    "piazza": "https://piazza.com",
    "gradescope": "https://www.gradescope.com",
    "overleaf": "https://www.overleaf.com",
    "spotify": "https://open.spotify.com",
    "discord": "https://discord.com/app",
    "slack": "https://app.slack.com",
}

_NATIVE_APP_NAMES = {
    "arc",
    "calendar",
    "chrome",
    "code",
    "cursor",
    "discord",
    "excel",
    "facetime",
    "finder",
    "firefox",
    "google chrome",
    "keynote",
    "mail",
    "messages",
    "music",
    "notes",
    "numbers",
    "outlook",
    "pages",
    "photos",
    "powerpoint",
    "preview",
    "reminders",
    "safari",
    "settings",
    "slack",
    "spotify",
    "system settings",
    "telegram",
    "terminal",
    "visual studio code",
    "vscode",
    "whatsapp",
    "word",
    "xcode",
    "zoom",
}

_SIMPLE_HOST_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$", re.I)
_DOMAIN_RE = re.compile(r"^(?:https?://)?(?:www\.)?(?:[a-z0-9][a-z0-9-]*\.)+[a-z]{2,}(?:/.*)?$", re.I)


def normalize_website_url(target, assume_dot_com=False):
    target = (target or "").strip().strip('"\'')
    target = re.sub(r"\s+(?:in|on)\s+(?:google\s+chrome|chrome)$", "", target, flags=re.I).strip()
    target = re.sub(r"^(?:the\s+)?(?:website|site)\s+", "", target, flags=re.I).strip()
    if not target:
        return None

    lowered = target.lower()
    if lowered in _KNOWN_SITE_URLS:
        return _KNOWN_SITE_URLS[lowered]
    if lowered.startswith("http://") or lowered.startswith("https://"):
        return target
    if lowered.startswith("www."):
        return f"https://{target}"
    if _DOMAIN_RE.match(target):
        if lowered.startswith("http://") or lowered.startswith("https://"):
            return target
        return f"https://{target}"
    if assume_dot_com and _SIMPLE_HOST_RE.match(lowered):
        return f"https://www.{lowered}.com"
    return None


def extract_requested_website_url(user_message):
    message = (user_message or "").strip()
    lowered = message.lower()
    for prefix in ("please ", "can you ", "could you ", "would you ", "iris ", "iris, ", "hey iris ", "hey iris, ",
                   "now ", "just ", "now just ", "go ahead and ", "actually ", "quickly ", "real quick "):
        if lowered.startswith(prefix):
            message = message[len(prefix):].strip()
            lowered = message.lower()

    if any(phrase in lowered for phrase in ("open app", "open application", "launch app", "launch application")):
        return None

    for connector in (" and ", " then ", " also ", " plus "):
        if connector in lowered:
            return None

    prefixes = (
        ("go to ", True),
        ("navigate to ", True),
        ("take me to ", True),
        ("pull up ", True),
        ("bring up ", True),
        ("open ", False),
    )
    for prefix, always_allow in prefixes:
        if lowered.startswith(prefix):
            target = message[len(prefix):].strip().strip(" .!?")
            if not target:
                return None
            if not always_allow and target.lower() in _NATIVE_APP_NAMES:
                return None
            return normalize_website_url(target, assume_dot_com=True)
    return None


def open_url(url):
    normalized = normalize_website_url(url, assume_dot_com=True)
    if normalized:
        url = normalized
    elif not url.startswith("http"):
        url = "https://" + url
    script = f'''
    tell application "Google Chrome"
        open location "{url}"
        activate
    end tell
    '''
    run_applescript(script)
    return f"Opened {url}."


def search_google(query):
    safe_query = query.replace(" ", "+").replace('"', "%22")
    url = f"https://www.google.com/search?q={safe_query}"
    open_url(url)
    return f"Searching Google for '{query}'."


def search_youtube(query):
    safe_query = query.replace(" ", "+").replace('"', "%22")
    url = f"https://www.youtube.com/results?search_query={safe_query}"
    open_url(url)
    return f"Searching YouTube for '{query}'."


def get_current_tab():
    script = '''
    tell application "Google Chrome"
        set t to active tab of front window
        return title of t & " — " & URL of t
    end tell
    '''
    return run_applescript(script)


def new_tab(url=None):
    if url:
        normalized = normalize_website_url(url, assume_dot_com=True)
        if normalized:
            url = normalized
        elif not url.startswith("http"):
            url = "https://" + url
        script = f'''
        tell application "Google Chrome"
            tell front window
                set newTab to make new tab with properties {{URL:"{url}"}}
            end tell
            activate
        end tell
        '''
    else:
        script = '''
        tell application "Google Chrome"
            tell front window
                make new tab
            end tell
            activate
        end tell
        '''
    run_applescript(script)
    return "New tab opened."


def close_tab():
    script = '''
    tell application "Google Chrome"
        tell front window
            close active tab
        end tell
    end tell
    '''
    run_applescript(script)
    return "Tab closed."


def parse_browser_command(user_message):
    prompt = f"""Parse this browser/Chrome command.

Message: \"{user_message}\"

Respond with ONLY a JSON object:
{{
    \"action\": \"open_url\" | \"search_google\" | \"search_youtube\" | \"new_tab\" | \"close_tab\" | \"current_tab\",
    \"query\": \"search term or URL or null\"
}}

Rules:
- \"go to X\", \"open X.com\", \"navigate to X\" → open_url, query = the URL
- \"search for X\", \"google X\", \"look up X\" → search_google, query = search term
- \"search youtube for X\", \"find X on youtube\" → search_youtube, query = search term
- \"new tab\", \"open a new tab\" → new_tab
- \"close tab\", \"close this tab\" → close_tab
- \"what tab\", \"current tab\", \"what am I on\" → current_tab
- For URLs, include the domain properly (e.g. \"youtube\" → \"youtube.com\")
"""
    response = safe_groq_completion(
        model="llama-3.1-8b-instant",
        messages=[{"role": "user", "content": prompt}],
        max_tokens=80,
    )
    return parse_llm_json(response.choices[0].message.content)


BROWSER_KEYWORDS = [
    "google",
    "search for",
    "look up",
    "go to",
    "open tab",
    "new tab",
    "close tab",
    "youtube",
    "browse",
    "navigate",
    "what tab",
    "current tab",
    "website",
]


def browser_action(user_message):
    msg = user_message.lower()

    if not any(kw in msg for kw in BROWSER_KEYWORDS):
        return None

    if any(w in msg for w in ["open app", "launch app"]):
        return None

    try:
        parsed = parse_browser_command(user_message)
        action = parsed.get("action")
        query = parsed.get("query") or ""

        if action == "open_url" and query:
            return open_url(query)
        if action == "search_google" and query:
            return search_google(query)
        if action == "search_youtube" and query:
            return search_youtube(query)
        if action == "new_tab":
            return new_tab()
        if action == "close_tab":
            return close_tab()
        if action == "current_tab":
            return get_current_tab()

        return None
    except Exception as e:
        print(f"[Browser error: {e}]")
        return None
