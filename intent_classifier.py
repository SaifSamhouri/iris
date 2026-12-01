"""Intent classification for routing user messages to appropriate action modules."""

import json
import logging
from capabilities.common import safe_groq_completion

logger = logging.getLogger("iris.intent_classifier")

_FAST_MODEL = "llama-3.1-8b-instant"  # 8B — used for all JSON parsing/routing (10x cheaper)
_MAIN_MODEL = "llama-3.3-70b-versatile"  # 70B — reserved for spoken responses only

# Short-input skip threshold for classifier
_CLASSIFIER_SKIP_WORDS = 4  # ≤ this many words → skip LLM, use keyword fallback directly

# Exact set of valid module names — filters hallucinated names from 8B output
_KNOWN_MODULES = frozenset([
    "mac", "calendar", "reminder", "notes", "contacts", "homekit",
    "system", "browser", "screen", "pomodoro", "timer", "email",
    "gmail", "outlook", "discord", "linkedin", "ui", "files",
    "exec", "git", "dnd",
])

_FILE_CREATION_SIGNALS = [
    "create a file", "create a folder", "create folder", "make a folder",
    "create a python", "create a c++", "create a javascript", "create a js",
    "write a file", "write a python", "write a c++", "write a javascript",
    "make a file", "make a python", "put a file",
    "implementation file", "header file", "implementation and", "header and",
    ".py file", ".cpp file", ".js file", ".hpp", ".cpp",
    "create an implementation", "create a header",
]


def classify_intent(user_message):
    """Use Groq LLM to classify which action modules to activate. Returns a set of module names, or None on failure."""
    # Skip classifier for very short inputs — keyword fallback handles these perfectly
    # and saves ~400 tokens per call.
    if len(user_message.split()) <= _CLASSIFIER_SKIP_WORDS:
        logger.info("Iris routing: skipping classifier (≤%s words)", _CLASSIFIER_SKIP_WORDS)
        return None  # signals brain to use keyword fallback

    prompt = f"""You are a routing system for a personal AI assistant named Iris. Given a user message, identify which action modules to activate.

Message: "{user_message}"

MODULES — activate ONLY what this message clearly needs:
mac: screenshots, battery %, volume/mute, wifi, music playback (play/pause/skip/stop/crank up/kill the music/turn it up/turn it down), open/quit apps, brightness, dark mode, bluetooth, new folder, minimize/maximize, CREATE or WRITE any file (code, text, scripts — e.g. "create a python file", "write a c++ file", "make a javascript script", "put a file in folder X"), move/copy/delete/rename files
calendar: schedule, events, classes, homework due, exams, today/tomorrow/this week, adding/removing events, "what's on", "what do I have", "what's coming up", "anything coming up", "what's my day looking like"
reminder: set a reminder, don't forget, alert me, remind me
notes: jot down, create a note, save this, log this, write down
contacts: phone number, email address, look up a person
homekit: bedroom/room lights, lamp, lighting on/off/dim/brighten, "it's dark in here", "turn on the lights", "brighten it up"
system: storage, disk space, RAM, CPU, running apps, network/internet speed, lagging, slow, "am I good on storage", "how much space"
browser: open a website, YouTube, search for something online, go to, open tab
screen: what's on screen, this error/code/text, what am I looking at, what am I reading, can you see this, what am I working on
pomodoro: focus session, focus timer, work session, study timer
timer: set a timer, countdown timer, timer for X minutes/seconds/hours, "in 10 minutes", "remind me in X"
email: check email, inbox, unread mail, Apple Mail
gmail: Gmail specifically, Google Drive, google email
outlook: Outlook, school email, MSU email, OneDrive
discord: Discord messages, Discord server
linkedin: LinkedIn
ui: click a button, fill in a form, type into, automate UI
files: find a file, where did I save, locate, find my [file], recent files, "find my resume"
exec: run a script, execute code, python/bash/node command
git: git status, commits, branch, working tree
dnd: do not disturb, silence notifications, focus mode

Interpret intent NATURALLY like a human would:
"kill the music" → ["mac"]
"it's dark in here" → ["homekit"]
"what's my day looking like" → ["calendar"]
"crank it up" → ["mac"]
"find my resume" → ["files"]
"how much juice do I have left" → ["mac"]
"anything coming up soon" → ["calendar"]
"am I good on storage" → ["system"]
"create a python file called main" → ["mac"]
"write a c++ file that swaps two integers" → ["mac"]
"make a javascript file in my project folder" → ["mac"]
"thanks" → []
"what do you think about X" → []

Return ONLY a JSON array of module names (lowercase strings). Empty array [] for pure conversation/questions.

Modules:"""

    try:
        response = safe_groq_completion(
            model=_FAST_MODEL,
            messages=[{"role": "user", "content": prompt}],
            max_tokens=60,
            temperature=0,
        )
        content = response.choices[0].message.content.strip()
        if not content or "[" not in content:
            # 8B returned empty or non-JSON — silent fallback to keywords
            return None
        content = content[content.index("["):content.rindex("]") + 1]
        modules = json.loads(content)
        # Filter to only known module names — prevents 8B hallucinations from activating dead code
        result = set(m for m in modules if isinstance(m, str) and m in _KNOWN_MODULES)
        # If nothing survived filtering, fall back to keywords
        if not result and modules:
            return None
        logger.info("Iris routing: %s", sorted(result) if result else "none (conversation)")
        return result
    except Exception:
        # Silent fallback — keyword routing handles it
        return None


def _sanitize_modules(modules, ml):
    """
    Post-classification fixup: remove modules that clearly don't apply.
    - Drop 'calendar' when the message is a file/folder creation request
      (the LLM frequently hallucinates calendar on these).
    """
    if modules is None:
        return modules
    mods = set(modules)
    if "mac" in mods and any(sig in ml for sig in _FILE_CREATION_SIGNALS):
        mods.discard("calendar")
        logger.info("Dropped calendar — file/folder creation detected")
    return mods


def _keyword_fallback(ml):
    """Safety net: keyword-based routing if LLM classifier fails. Returns a set of module names."""
    modules = set()
    if any(s in ml for s in [
        "screenshot", "battery", "volume", "mute", "unmute",
        "wifi", "internet", "ip address", "empty trash",
        "music", "song", "play", "pause", "skip", "next track", "what's playing",
        "open ", "launch ", "quit ", "close app",
        "brightness", "dark mode", "light mode", "appearance",
        "bluetooth", "airdrop", "hotspot",
        "finder", "terminal", "new folder",
        "minimize", "maximize", "fullscreen",
        "new tab", "new window",
        # Folder creation
        "create a folder", "create folder", "make a folder", "make folder",
        "new folder called", "folder called", "folder named",
        # Deletion — strong mac signals, take priority over calendar keyword matches
        "delete ", "delete the", "remove the", "erase the",
        "get rid of", "trash the", "wipe the",
        # File creation — these go through mac_action → generate_mac_command
        "create a file", "create a python", "create a c++", "create a javascript",
        "create a js ", "write a file", "write a python", "write a c++",
        "write a javascript", "write a js ", "write a html", "write a css",
        "make a file", "make a python", "put a file", "put the file",
        "put a c++", "put a python", "put a js", "put a javascript",
        ".py file", ".cpp file", ".js file", ".txt file", ".html file", ".css file",
    ]):
        modules.add("mac")
    if any(w in ml for w in [
        "calendar", "event", "schedule", "appointment", "meeting",
        "upcoming", "next event", "exam", "homework", "hw", "due",
        "class", "project", "assignment", "quiz", "finals", "midterm",
        "coming up", "this week", "next week", "week from",
        "what do i have", "what's on", "when is my", "when's my", "do i have",
        "today", "tomorrow", "add", "book",
    ]):
        modules.add("calendar")
    if any(w in ml for w in ["remind", "reminder", "don't forget", "remember to", "set a reminder"]):
        modules.add("reminder")
    if any(w in ml for w in ["note", "jot", "write down", "save this", "make a note", "log this"]):
        modules.add("notes")
    if any(w in ml for w in ["contact", "phone number", "number for", "who is", "email address", "address for"]):
        modules.add("contacts")
    if any(w in ml for w in ["light", "lights", "lamp", "dim", "bright", "bedroom", "homekit"]):
        modules.add("homekit")
    if any(w in ml for w in [
        "storage", "disk", "space", "ram", "memory", "cpu", "processor",
        "uptime", "running apps", "open apps", "network speed", "internet speed",
        "system", "performance", "lagging", "running slow",
    ]):
        modules.add("system")
    if any(w in ml for w in [
        "youtube", "search for", "look up", "go to", "open tab",
        "new tab", "close tab", "browse", "website", "navigate", "current tab",
    ]):
        modules.add("browser")
    if any(w in ml for w in [
        "my screen", "what am i looking at", "what am i reading",
        "what's open", "what app is open", "what app am i in",
        "read my screen", "describe my screen", "look at my screen",
        "can you see my screen", "what does my screen",
        "what am i working on", "what is this", "what's this",
        "can you see this", "this error", "this code", "this text",
        "this page", "what does this say", "what does this mean",
        "explain what i'm looking at", "what's on screen",
    ]):
        modules.add("screen")
    if any(w in ml for w in ["focus", "pomodoro", "focus session", "focus timer", "work session"]):
        modules.add("pomodoro")
    if any(w in ml for w in ["timer", "set a timer", "start a timer", "countdown"]):
        modules.add("timer")
    if any(w in ml for w in ["email", "inbox", "unread", "mail", "read my email", "check email"]):
        modules.add("email")
    if any(w in ml for w in ["gmail", "google drive", "drive", "google email"]):
        modules.add("gmail")
    if any(w in ml for w in ["outlook", "onedrive", "microsoft email", "msu email", "school email"]):
        modules.add("outlook")
    if "discord" in ml:
        modules.add("discord")
    if "linkedin" in ml:
        modules.add("linkedin")
    if any(w in ml for w in ["click", "button", "fill in", "type into", "select ", "dropdown", "press "]):
        modules.add("ui")
    if any(w in ml for w in [
        "find file", "find the file", "where is", "where did i save",
        "locate", "search for file", "find my", "recent files", "find all",
    ]):
        modules.add("files")
    if any(w in ml for w in ["run ", "execute ", "python ", "bash ", "node ", "start the script"]):
        modules.add("exec")
    if any(w in ml for w in ["git", "commit", "branch", "working tree", "uncommitted", "last commit"]):
        modules.add("git")
    if any(w in ml for w in ["do not disturb", "dnd", "focus mode", "silence notifications"]):
        modules.add("dnd")
    logger.info("Iris routing (fallback): %s", sorted(modules) if modules else "none (conversation)")
    return modules
