import json
import os
import re
import shutil
import subprocess
import glob
from datetime import datetime


def _extract_json(text: str) -> dict:
    """Parse JSON from LLM response, stripping markdown fences if present."""
    text = text.strip()
    # Strip ```json ... ``` or ``` ... ``` wrappers
    text = re.sub(r'^```(?:json)?\s*', '', text, flags=re.I)
    text = re.sub(r'\s*```$', '', text)
    text = text.strip()
    # Find the outermost {...} block in case there's leading/trailing text
    m = re.search(r'\{[\s\S]*\}', text)
    if m:
        return json.loads(m.group())
    return json.loads(text)

from briefing import generate_briefing
from llm_client import call_with_fallback
from calendar_control import (
    add_event,
    delete_event,
    get_events_in_range,
    get_next_event,
    get_todays_events,
    get_tomorrows_events,
    get_upcoming_events,
)
from capabilities.browser import (
    close_tab as browser_close_tab,
    get_current_tab as browser_get_current_tab,
    new_tab as browser_new_tab,
    open_url as browser_open_url,
    search_google as browser_search_google,
    search_youtube as browser_search_youtube,
)
from capabilities.files import _FILE_NOISE, find_files as capability_find_files, find_recent_files as capability_find_recent_files
from capabilities.messages import (
    _resolve_contact_alias,
    read_dm_summary,
    read_group_chat as read_group_chat_transcript,
    read_last_message as read_last_dm_message,
    send_quick_reply,
    send_imessage,
)
from capabilities.system_monitor import (
    get_cpu,
    get_memory,
    get_network_speed,
    get_running_apps,
    get_storage,
    get_uptime,
)
from homekit_control import SHORTCUTS, run_shortcut
from integrations import add_reminder as reminders_add_reminder
from integrations import complete_reminder as reminders_complete_reminder
from integrations import get_reminders as reminders_get_reminders
from mac_control import run_applescript, run_terminal_command
from search import search as live_search
import voice


_SYSTEM_PATH_PREFIXES = (
    "/System",
    "/Library",
    "/Applications",
    "/usr",
    "/bin",
    "/sbin",
    "/etc",
)


def _expand_path(path):
    expanded = os.path.expanduser((path or "").strip())
    if not os.path.isabs(expanded):
        expanded = os.path.join(os.path.expanduser("~"), expanded)
    return os.path.abspath(expanded)


def _ensure_safe_user_path(path):
    expanded = _expand_path(path)
    home = os.path.abspath(os.path.expanduser("~"))
    if not (
        expanded == home
        or expanded.startswith(home + os.sep)
        or expanded == "/tmp"
        or expanded.startswith("/tmp" + os.sep)
    ):
        raise ValueError("Path must be inside your home directory or /tmp.")
    if any(expanded == prefix or expanded.startswith(prefix + os.sep) for prefix in _SYSTEM_PATH_PREFIXES):
        raise ValueError("That path is blocked for safety.")
    return expanded


def _spotlight_matches(query, location="~", limit=10):
    expanded = os.path.expanduser(location)

    def _run(q):
        result = subprocess.run(
            ["mdfind", "-onlyin", expanded, "-name", q],
            capture_output=True, text=True, timeout=10,
        )
        return [
            line for line in result.stdout.strip().split("\n")
            if line.strip() and not any(noise in line for noise in _FILE_NOISE)
        ]

    # Try exact query, then separator variations
    for variant in [
        query,
        query.replace(" ", "_"),
        query.replace(" ", "-"),
        query.replace("_", " "),
        re.sub(r"[\s_\-]+", "", query),
    ]:
        lines = _run(variant)
        if lines:
            return lines[:limit]
    return []


def _fuzzy_find_file(query, limit=5):
    """Scan common dirs for a file whose normalized name matches the query."""
    def _norm(s):
        return re.sub(r"[\s_\-]+", "", os.path.splitext(s)[0].lower())

    query_norm = _norm(query)
    search_dirs = [
        os.path.expanduser("~/Desktop"),
        os.path.expanduser("~/Documents"),
        os.path.expanduser("~/Downloads"),
    ]
    matches = []
    for d in search_dirs:
        try:
            for f in os.listdir(d):
                if _norm(f) == query_norm:
                    matches.append(os.path.join(d, f))
        except Exception:
            pass
    return matches[:limit]


def send_message(contact, content, platform="imessage"):
    if (platform or "imessage").lower() != "imessage":
        return f"Unsupported messaging platform: {platform}."
    resolved_contact = _resolve_contact_alias(contact)
    return send_imessage(resolved_contact, content)


def quick_reply(content, contact=None):
    resolved_contact = _resolve_contact_alias(contact) if contact else None
    return send_quick_reply(content, resolved_contact)


def read_last_message(contact, sent_by_me=False):
    resolved_contact = _resolve_contact_alias(contact)
    return read_last_dm_message(resolved_contact, sent_by_me=sent_by_me)


def summarize_messages(contact, limit=25):
    resolved_contact = _resolve_contact_alias(contact)
    return read_dm_summary(resolved_contact, limit=limit)


def read_group_chat(chat_name, period="today", limit=30):
    return read_group_chat_transcript(chat_name, limit=limit, date_filter=period)


def get_calendar(timeframe, start_date=None, end_date=None, keyword=None):
    normalized = (timeframe or "").lower()
    if normalized == "today":
        return get_todays_events()
    if normalized == "tomorrow":
        return get_tomorrows_events()
    if normalized in {"next_event", "next"}:
        return get_next_event()
    if normalized in {"upcoming", "week", "this_week", "next_7_days"}:
        return get_upcoming_events(7)
    if normalized in {"range", "custom"}:
        if not start_date:
            return "Need start_date for a calendar range query."
        if not end_date:
            end_date = start_date
        start_dt = datetime.strptime(start_date, "%Y-%m-%d").date()
        end_dt = datetime.strptime(end_date, "%Y-%m-%d").date()
        return get_events_in_range(start_dt, end_dt, keyword=keyword)
    return f"Unknown calendar timeframe '{timeframe}'."


def add_calendar_event(title, date, time=None, duration_minutes=60, calendar="Home"):
    time_part = time or "12:00 PM"
    result = add_event(title=title, date_str=f"{date} {time_part}", duration_minutes=duration_minutes, calendar=calendar)
    if result:
        return result
    return "Couldn't create the event. Calendar may need permission."


def delete_calendar_event(title):
    return delete_event(title)


def get_reminders(window_hours=None):
    if window_hours is None:
        return reminders_get_reminders()
    return reminders_get_reminders(window_hours=window_hours)


def add_reminder(title, date=None, time=None, list_name="Reminders"):
    return reminders_add_reminder(title=title, date_str=date, time_str=time, list_name=list_name)


def complete_reminder(title):
    return reminders_complete_reminder(title)


def set_light(preset, brightness=None):
    from homekit_control import (
        _COLORS, _BRIGHTNESS_LEVELS, _color_brightness_shortcut,
        _save_color, _load_color, _clear_color,
        _save_brightness, _load_brightness, run_shortcut, SHORTCUTS,
    )
    color = (preset or "").lower().strip()
    level = (brightness or "").lower().strip() or None

    # on/off
    if color == "off":
        _clear_color()
        run_shortcut(SHORTCUTS["off"])
        return "Light's off."
    if color == "on":
        run_shortcut(SHORTCUTS["on"])
        return "Light's on."

    # Pure brightness (no color in preset)
    if color in _BRIGHTNESS_LEVELS and not level:
        level = color
        color = None

    # Resolve effective color and brightness using state
    effective_color = color if color in _COLORS else _load_color()
    effective_brightness = level if level in _BRIGHTNESS_LEVELS else _load_brightness()

    # Save new state
    if color in _COLORS:
        _save_color(color)
    if level in _BRIGHTNESS_LEVELS:
        _save_brightness(level)

    # Pick the right shortcut
    if effective_color and effective_brightness:
        shortcut = _color_brightness_shortcut(effective_color, effective_brightness)
    elif effective_color:
        shortcut = SHORTCUTS.get(effective_color, f"Iris Light {effective_color.title()}")
    elif effective_brightness:
        shortcut = SHORTCUTS.get(effective_brightness)
    else:
        return "Not sure what to do with the light."

    print(f"[HomeKit] → {shortcut}", flush=True)
    run_shortcut(shortcut)

    if not color and level:
        if level == "dim": return "Dimmed the light."
        if level == "medium": return "Set to medium brightness."
        return "Full brightness."
    return f"Light set to {preset}{(' ' + brightness) if brightness else ''}."


def search_web(query):
    result = live_search(query, user_message=query)
    return result or "No live results found."


def get_weather(location="Lansing Michigan"):
    query = f"weather today {location}"
    result = live_search(query, user_message=query)
    return result or f"No weather results found for {location}."


def morning_briefing():
    return generate_briefing()


def open_url(url):
    return browser_open_url(url)


def search_google(query):
    return browser_search_google(query)


def search_youtube(query):
    return browser_search_youtube(query)


def new_tab(url=None):
    return browser_new_tab(url)


def close_tab():
    return browser_close_tab()


def get_current_tab():
    return browser_get_current_tab()


def find_files(query, location="~"):
    return capability_find_files(query, location=location)


def find_recent_files(extension=None, location="~/Desktop"):
    return capability_find_recent_files(extension=extension, location=location)


def open_file(path):
    expanded = os.path.expanduser(path)
    target = expanded if os.path.exists(expanded) else None
    if target is None:
        matches = _spotlight_matches(path, location="~")
        if not matches:
            matches = _fuzzy_find_file(path)
        if not matches:
            return f"Couldn't find a file matching '{path}'."
        target = matches[0]
    safe_target = _ensure_safe_user_path(target)
    subprocess.run(["open", safe_target], capture_output=True, text=True, timeout=10)
    return f"Opened {safe_target}."


def create_folder(path):
    safe_path = _ensure_safe_user_path(path)
    os.makedirs(safe_path, exist_ok=True)
    return f"Created folder at {safe_path}."


def write_file(path, content):
    safe_path = _ensure_safe_user_path(path)
    parent = os.path.dirname(safe_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(safe_path, "w", encoding="utf-8") as handle:
        handle.write(content or "")
    return f"Created {os.path.basename(safe_path)}."


def create_or_edit_word_doc(instruction: str, filename: str = None):
    from capabilities.word_doc import create_word_doc, edit_word_doc

    _STOPWORDS = {
        'a', 'an', 'the', 'and', 'or', 'but', 'in', 'on', 'at', 'to', 'for',
        'of', 'with', 'me', 'my', 'i', 'you', 'it', 'is', 'be', 'do', 'write',
        'create', 'make', 'open', 'new', 'word', 'document', 'doc', 'about',
        'please', 'just', 'some', 'more', 'that', 'this', 'its',
    }

    def _find_doc(hint):
        """Find a .docx file by keyword matching across common dirs."""
        search_dirs = [
            os.path.expanduser("~/Desktop"),
            os.path.expanduser("~/Documents"),
            os.path.expanduser("~/Downloads"),
        ]
        keywords = [w for w in re.sub(r'[^a-z0-9\s]', '', hint.lower()).split()
                    if w not in _STOPWORDS and len(w) > 2]
        if not keywords:
            return None

        def _clean(matches):
            # Filter out Word lock files (~$ prefix) and return most recently modified
            real = [f for f in matches if not os.path.basename(f).startswith('~$')]
            return sorted(real, key=os.path.getmtime, reverse=True)

        for d in search_dirs:
            # Try full phrase first (spaces → underscores or spaces)
            for sep in ('_', ' '):
                phrase = sep.join(keywords)
                hits = _clean(glob.glob(os.path.join(d, f"*{phrase}*.docx")))
                if hits:
                    return hits[0]
            # Try each significant keyword individually
            for kw in keywords:
                hits = _clean(glob.glob(os.path.join(d, f"*{kw}*.docx")))
                if hits:
                    return hits[0]
        return None

    if filename:
        found = _find_doc(filename)
        if found:
            return edit_word_doc(found, instruction, call_with_fallback)
        return f"Couldn't find a Word document matching '{filename}'. Try being more specific or check your Desktop/Documents."

    # Generate a topic-based filename from the instruction keywords
    keywords = [w for w in re.sub(r'[^a-z0-9\s]', '', instruction.lower()).split()
                if w not in _STOPWORDS and len(w) > 2][:4]
    doc_filename = "_".join(keywords) + ".docx" if keywords else None

    prompt = f"Write the following as a complete, well-formatted document. Return only the document content:\n\n{instruction}"
    content = call_with_fallback([{"role": "user", "content": prompt}])
    return create_word_doc(content, doc_filename)


def create_or_edit_excel_doc(instruction: str, filename: str = None):
    from capabilities.excel_doc import create_excel_doc, edit_excel_doc

    _STOPWORDS = {
        'a', 'an', 'the', 'and', 'or', 'but', 'in', 'on', 'at', 'to', 'for',
        'of', 'with', 'me', 'my', 'i', 'you', 'it', 'is', 'be', 'do', 'write',
        'create', 'make', 'open', 'new', 'excel', 'spreadsheet', 'sheet', 'about',
        'please', 'just', 'some', 'more', 'that', 'this', 'its',
    }

    def _find_xlsx(hint):
        """Find a .xlsx file by keyword matching across common dirs."""
        search_dirs = [
            os.path.expanduser("~/Desktop"),
            os.path.expanduser("~/Documents"),
            os.path.expanduser("~/Downloads"),
        ]
        keywords = [w for w in re.sub(r'[^a-z0-9\s]', '', hint.lower()).split()
                    if w not in _STOPWORDS and len(w) > 2]
        if not keywords:
            return None

        def _clean(matches):
            real = [f for f in matches if not os.path.basename(f).startswith('~$')]
            return sorted(real, key=os.path.getmtime, reverse=True)

        for d in search_dirs:
            for sep in ('_', ' '):
                phrase = sep.join(keywords)
                hits = _clean(glob.glob(os.path.join(d, f"*{phrase}*.xlsx")))
                if hits:
                    return hits[0]
            for kw in keywords:
                hits = _clean(glob.glob(os.path.join(d, f"*{kw}*.xlsx")))
                if hits:
                    return hits[0]
        return None

    if filename:
        found = _find_xlsx(filename)
        if found:
            return edit_excel_doc(found, instruction, call_with_fallback)
        return f"Couldn't find an Excel file matching '{filename}'. Try being more specific or check your Desktop/Documents."

    keywords = [w for w in re.sub(r'[^a-z0-9\s]', '', instruction.lower()).split()
                if w not in _STOPWORDS and len(w) > 2][:4]
    doc_filename = "_".join(keywords) + ".xlsx" if keywords else None

    prompt = f"The user wants to create a spreadsheet. Based on the instruction below, return ONLY a JSON object:\n{{\"headers\": [\"Col1\", \"Col2\", ...], \"rows\": [[\"val1\", \"val2\"], ...]}}\n\nInstruction: {instruction}\n\nRules:\n- Choose logical column headers based on the data type\n- Generate realistic, complete data rows\n- No commentary, no markdown fences, just the JSON"
    response = call_with_fallback([{"role": "user", "content": prompt}])
    try:
        data = _extract_json(response)
        headers = data.get("headers")
        rows = data.get("rows", [])
    except Exception:
        return "Could not parse spreadsheet data from LLM response."

    return create_excel_doc(rows, headers, doc_filename)


def transfer_doc_to_excel(source_filename: str, instruction: str):
    from capabilities.excel_doc import create_excel_doc
    import json

    search_dirs = [
        os.path.expanduser("~/Desktop"),
        os.path.expanduser("~/Documents"),
        os.path.expanduser("~/Downloads"),
    ]
    _TRANSFER_STOPWORDS = {
        'a', 'an', 'the', 'and', 'or', 'but', 'in', 'on', 'at', 'to', 'for',
        'of', 'with', 'me', 'my', 'i', 'you', 'it', 'is', 'be', 'do',
        'transfer', 'convert', 'put', 'move', 'export', 'excel', 'spreadsheet',
        'document', 'doc', 'file', 'sheet', 'please', 'just', 'that', 'this',
    }
    cleaned_phrase = re.sub(r'[^a-z0-9\s]', '', source_filename.lower()).strip()
    keywords = [w for w in cleaned_phrase.split() if w and len(w) > 2 and w not in _TRANSFER_STOPWORDS]
    if not keywords:
        return f"Could not identify a filename from '{source_filename}'."

    phrase_underscore = cleaned_phrase.replace(' ', '_')
    phrase_space = cleaned_phrase

    def _clean(matches):
        real = [f for f in matches if not os.path.basename(f).startswith('~$')]
        return sorted(real, key=os.path.getmtime, reverse=True)

    source_path = None
    for d in search_dirs:
        # Try full-phrase variants first (e.g., "grocery list" → "grocery_list.docx")
        for phrase in (phrase_underscore, phrase_space):
            for ext in ('.docx', '.txt', '.csv', '.md'):
                hits = _clean(glob.glob(os.path.join(d, f"*{phrase}*{ext}")))
                if hits:
                    source_path = hits[0]
                    break
            if source_path:
                break
        if source_path:
            break
        # Fall back to individual keywords
        for kw in keywords:
            for ext in ('.docx', '.txt', '.csv', '.md'):
                hits = _clean(glob.glob(os.path.join(d, f"*{kw}*{ext}")))
                if hits:
                    source_path = hits[0]
                    break
            if source_path:
                break
        if source_path:
            break

    if not source_path:
        return f"Couldn't find a document matching '{source_filename}'. Check your Desktop/Documents/Downloads."

    # Read source content
    try:
        if source_path.lower().endswith('.docx'):
            from docx import Document
            doc = Document(source_path)
            source_text = "\n".join([p.text for p in doc.paragraphs if p.text.strip()])
        else:
            with open(source_path, 'r', encoding='utf-8') as f:
                source_text = f.read()
    except Exception as e:
        return f"Could not read source document: {e}"

    if not source_text.strip():
        return "Source document is empty."

    prompt = f"Here is a document:\n\n{source_text}\n\nInstruction: {instruction}\n\nExtract the structured data from this document and return ONLY a JSON object:\n{{\"headers\": [\"Col1\", \"Col2\", ...], \"rows\": [[\"val1\", \"val2\"], ...]}}\n\nRules:\n- Choose column headers that best represent the data structure described in the instruction\n- Each row should be one logical record (e.g. one day, one item, one transaction)\n- If values look like currency, keep the $ sign\n- No commentary, no markdown fences, just the JSON"
    response = call_with_fallback([{"role": "user", "content": prompt}])
    try:
        data = _extract_json(response)
        headers = data.get("headers")
        rows = data.get("rows", [])
    except Exception:
        return "Could not parse structured data from LLM response."

    if not rows:
        return "LLM returned empty data."

    output_filename = os.path.basename(source_path).rsplit('.', 1)[0] + "_data.xlsx"
    result = create_excel_doc(rows, headers, output_filename)
    return f"Transferred data from {os.path.basename(source_path)} to {output_filename} and opened it."


def move_path(source, destination):
    safe_source = _ensure_safe_user_path(source)
    safe_destination = _ensure_safe_user_path(destination)
    parent = os.path.dirname(safe_destination)
    if parent:
        os.makedirs(parent, exist_ok=True)
    shutil.move(safe_source, safe_destination)
    return f"Moved {safe_source} to {safe_destination}."


def copy_path(source, destination):
    safe_source = _ensure_safe_user_path(source)
    safe_destination = _ensure_safe_user_path(destination)
    parent = os.path.dirname(safe_destination)
    if parent:
        os.makedirs(parent, exist_ok=True)
    if os.path.isdir(safe_source):
        shutil.copytree(safe_source, safe_destination, dirs_exist_ok=True)
    else:
        shutil.copy2(safe_source, safe_destination)
    return f"Copied {safe_source} to {safe_destination}."


def delete_path(path):
    safe_path = _ensure_safe_user_path(path)
    if os.path.isdir(safe_path):
        shutil.rmtree(safe_path)
    else:
        os.remove(safe_path)
    return f"Deleted {safe_path}."


def get_storage_info():
    return get_storage()


def get_memory_info():
    return get_memory()


def get_cpu_info():
    return get_cpu()


def get_uptime_info():
    return get_uptime()


def get_running_apps_info():
    return get_running_apps()


def get_network_speed_info():
    return get_network_speed()


def _current_volume():
    current_str = run_applescript("output volume of (get volume settings)")
    try:
        return int(str(current_str).strip())
    except Exception:
        return 50


def take_screenshot(destination="desktop"):
    normalized = (destination or "desktop").lower().strip()
    if normalized == "desktop":
        path = os.path.expanduser("~/Desktop/iris_screenshot.png")
    elif normalized == "downloads":
        path = os.path.expanduser("~/Downloads/iris_screenshot.png")
    else:
        safe_destination = _ensure_safe_user_path(destination)
        if os.path.isdir(safe_destination) or not os.path.splitext(safe_destination)[1]:
            os.makedirs(safe_destination, exist_ok=True)
            path = os.path.join(safe_destination, "iris_screenshot.png")
        else:
            parent = os.path.dirname(safe_destination)
            if parent:
                os.makedirs(parent, exist_ok=True)
            path = safe_destination
    subprocess.run(["screencapture", "-x", path], capture_output=True, text=True, timeout=10)
    return "Screenshot saved."


def analyze_screen(query="look at my screen"):
    from capabilities.screen import screen_awareness
    return screen_awareness(query)


def open_application(name):
    safe_name = name.replace('"', '\\"')
    run_applescript(f'tell application "{safe_name}" to activate')
    return f"Opened {name}."


def quit_application(name):
    safe_name = name.replace('"', '\\"')
    run_applescript(f'tell application "{safe_name}" to quit')
    return f"Quit {name}."


def control_media(action):
    normalized = (action or "").lower().strip()

    # Detect if Spotify is running — prefer Spotify when active
    try:
        _sp = subprocess.run(["pgrep", "-x", "Spotify"], capture_output=True, text=True, timeout=3)
        _spotify_running = _sp.returncode == 0
    except Exception:
        _spotify_running = False

    if _spotify_running:
        if normalized == "play":
            run_applescript('tell application "Spotify" to play')
            return "Playback resumed."
        if normalized in ("pause", "stop"):
            run_applescript('tell application "Spotify" to pause')
            return "Playback paused."
        if normalized == "next":
            run_applescript('tell application "Spotify" to next track')
            return "Skipped to the next track."
        if normalized == "previous":
            run_applescript('tell application "Spotify" to previous track')
            return "Went back to the previous track."
        if normalized == "current_track":
            track = run_applescript('tell application "Spotify" to get name of current track')
            artist = run_applescript('tell application "Spotify" to get artist of current track')
            if track and not track.startswith("Error"):
                return f"Now playing {track} by {artist}."
            # Fall through to Music check below
        if normalized == "shuffle":
            run_applescript('tell application "Spotify" to set shuffling to true')
            return "Shuffle enabled on Spotify."

    # Apple Music fallback (and current_track fallback when Spotify had nothing)
    if normalized == "play":
        run_applescript('tell application "Music" to play')
        return "Playback resumed."
    if normalized == "pause":
        run_applescript('tell application "Music" to pause')
        return "Playback paused."
    if normalized == "stop":
        run_applescript('tell application "Music" to pause')
        return "Playback paused."
    if normalized == "next":
        run_applescript('tell application "Music" to next track')
        return "Skipped to the next track."
    if normalized == "previous":
        run_applescript('tell application "Music" to previous track')
        return "Went back to the previous track."
    if normalized == "current_track":
        track = run_applescript('tell application "Music" to get name of current track')
        artist = run_applescript('tell application "Music" to get artist of current track')
        if track:
            return f"Now playing {track} by {artist}."
        return "Nothing is playing right now."
    if normalized == "shuffle":
        run_applescript('tell application "Music" to set shuffle enabled to true')
        run_applescript('tell application "Music" to play')
        return "Shuffle enabled and playing."
    return f"Unknown media action: {action}."


def set_volume(level=None, delta=None, mute=None):
    current = _current_volume()
    if mute is True:
        run_applescript("set volume output muted true")
        return "Muted."
    if mute is False:
        run_applescript("set volume output muted false")
        return "Unmuted."
    if level is not None:
        new_volume = max(0, min(100, int(level)))
        run_applescript(f"set volume output volume {new_volume}")
        return f"Volume set to {new_volume}."
    if delta is not None:
        new_volume = max(0, min(100, current + int(delta)))
        run_applescript(f"set volume output volume {new_volume}")
        return f"Volume set to {new_volume}."
    return f"Volume is at {current}."


def set_dark_mode(enabled):
    value = "true" if enabled else "false"
    run_applescript(
        'tell application "System Events" to tell appearance preferences to set dark mode to ' + value
    )
    return "Dark mode enabled." if enabled else "Dark mode disabled."


def set_bluetooth(enabled):
    blueutil_path = run_terminal_command("command -v blueutil")
    if not blueutil_path or "not found" in blueutil_path.lower() or "error" in blueutil_path.lower():
        return "Bluetooth control is unavailable because blueutil is not installed."
    state = "1" if enabled else "0"
    result = run_terminal_command(f'"{blueutil_path.strip()}" --power {state}')
    if result and "error" in result.lower():
        return result
    return "Bluetooth enabled." if enabled else "Bluetooth disabled."


def sleep_mac():
    run_applescript('tell application "System Events" to sleep')
    return "Mac going to sleep."


def restart_mac():
    run_applescript('tell application "System Events" to restart')
    return "Restarting."


def shutdown_mac():
    run_applescript('tell application "System Events" to shut down')
    return "Shutting down."


def set_do_not_disturb(enabled):
    import urllib.parse
    shortcut = "Iris DND On" if enabled else "Iris DND Off"
    result_msg = "Do Not Disturb enabled." if enabled else "Do Not Disturb disabled."

    # Tier 1: Shortcuts Events via osascript — has Focus entitlements, synchronous
    try:
        script = f'tell application "Shortcuts Events" to run shortcut "{shortcut}"'
        result = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True, text=True, timeout=8
        )
        if result.returncode == 0:
            return result_msg
    except Exception:
        pass

    # Tier 2: URL scheme via open — async but works as fallback
    try:
        url = f"shortcuts://run-shortcut?name={urllib.parse.quote(shortcut)}"
        subprocess.Popen(["open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return result_msg
    except Exception:
        return "I couldn't toggle Do Not Disturb. You may need to set up the Focus shortcuts."


def set_voice_rate(mode):
    normalized = (mode or "").lower().strip()
    rate_map = {
        "faster": 240,
        "fast": 240,
        "slower": 160,
        "slow": 160,
        "normal": 200,
        "default": 200,
    }
    if normalized not in rate_map:
        return f"Unknown voice speed: {mode}."
    voice._speak_rate = rate_map[normalized]
    if rate_map[normalized] > 200:
        return "Got it, speaking faster now."
    if rate_map[normalized] < 200:
        return "Got it, speaking slower now."
    return "Got it, speaking at normal speed now."


def click_element(description):
    from capabilities.screen_control import find_and_click_with_fallback
    app_hint = None
    try:
        from capabilities.screen import get_frontmost_app
        app_hint = get_frontmost_app()
    except Exception:
        pass
    return find_and_click_with_fallback(description, app_hint=app_hint)


def type_text(text):
    from capabilities.screen_control import type_text as _type_text
    return _type_text(text)


def scroll_screen(direction, amount=3):
    from capabilities.screen_control import scroll
    return scroll(direction, amount)


def press_key(key):
    from capabilities.screen_control import press_key as _press_key
    return _press_key(key)


def get_credential(service):
    from capabilities.keychain import get_internet_password
    result = get_internet_password(service)
    if not result:
        return f"No credentials found for {service} in Keychain."
    return f"Found credentials for {service}. Username: {result['username']}. Ready to autofill on confirmation."


def autofill_login(service, url=None):
    """
    Full login flow: find fields with retry, fill credentials, verify result,
    detect 2FA prompts, and report what happened.
    """
    import subprocess
    import time
    from capabilities.keychain import get_internet_password
    from capabilities.screen_control import (
        _pg,
        find_and_click,
        press_key as _key,
        type_text as _type,
        verify_action,
        watch_screen,
    )

    creds = get_internet_password(service)
    if not creds:
        return f"No credentials found for {service} in Keychain."

    # Step 1: Detect if Chrome is the active browser
    result = subprocess.run(["pgrep", "-x", "Google Chrome"], capture_output=True)
    chrome_active = result.returncode == 0

    # Step 2: If Chrome is active, try JavaScript injection first
    js_success = False
    if chrome_active:
        try:
            from accessibility import chrome_execute_js
            username = creds["username"].replace("\\", "\\\\").replace('"', '\\"')
            password = creds["password"].replace("\\", "\\\\").replace('"', '\\"')

            # Try to find username/email field via DOM selectors
            username_selectors = [
                'document.querySelector(\'input[type="email"]\')',
                'document.querySelector(\'input[type="text"][name*="user"]\')',
                'document.querySelector(\'input[type="text"][name*="email"]\')',
                'document.querySelector(\'input[name="login"]\')',
                'document.querySelector(\'input[id*="user"]\')',
                'document.querySelector(\'input[id*="email"]\')',
                'document.querySelector(\'input[autocomplete="username"]\')',
                'document.querySelector(\'input[autocomplete="email"]\')',
            ]
            username_field = None
            for selector in username_selectors:
                js = f"({selector}) ? 1 : 0"
                if chrome_execute_js(js).strip() == "1":
                    username_field = selector
                    break

            # Try to find password field via DOM selectors
            password_selectors = [
                'document.querySelector(\'input[type="password"]\')',
                'document.querySelector(\'input[name*="pass"]\')',
                'document.querySelector(\'input[id*="pass"]\')',
                'document.querySelector(\'input[autocomplete="current-password"]\')',
            ]
            password_field = None
            for selector in password_selectors:
                js = f"({selector}) ? 1 : 0"
                if chrome_execute_js(js).strip() == "1":
                    password_field = selector
                    break

            # If both fields found, fill them via JavaScript
            if username_field and password_field:
                # Fill username
                js = f"{username_field}.focus(); {username_field}.value = '{username}'; {username_field}.dispatchEvent(new Event('input', {{bubbles: true}})); {username_field}.dispatchEvent(new Event('change', {{bubbles: true}}));"
                chrome_execute_js(js)
                time.sleep(0.2)

                # Fill password
                js = f"{password_field}.focus(); {password_field}.value = '{password}'; {password_field}.dispatchEvent(new Event('input', {{bubbles: true}})); {password_field}.dispatchEvent(new Event('change', {{bubbles: true}}));"
                chrome_execute_js(js)
                time.sleep(0.2)

                # Find and click submit button
                submit_selectors = [
                    'document.querySelector(\'button[type="submit"]\')',
                    'document.querySelector(\'input[type="submit"]\')',
                    'document.querySelector(\'button:not([type])\')',
                ]
                for selector in submit_selectors:
                    js = f"if ({selector}) {{ {selector}.click(); return 'clicked'; }} return 'not found';"
                    if chrome_execute_js(js).strip() == "clicked":
                        js_success = True
                        break

                if js_success:
                    watch_screen(
                        "a dashboard, home page, 2FA prompt, or error message is visible",
                        interval=1.0,
                        max_checks=6,
                    )
                    verification = verify_action("successful login, dashboard, or home page — not an error or 2FA prompt")
                    _2fa_signals = (
                        "two-factor", "2fa", "verification code", "authenticator",
                        "code sent", "one-time", "totp", "sms code", "confirm your identity",
                        "enter the code", "check your phone", "verification", "approve",
                        "push notification", "google prompt",
                    )
                    if any(sig in verification.lower() for sig in _2fa_signals):
                        return f"Credentials submitted for {service}. {verification} — What's the code?"
                    return f"Login submitted for {service} via Chrome. {verification}"
        except Exception:
            # JS injection failed, fall through to vision-based approach
            pass

    # Step 3: Vision-based fallback (existing approach)
    if url:
        from capabilities.browser import open_url as _open
        _open(url)
        time.sleep(1.5)  # Give page time to start rendering
        watch_screen(
            "a login form, username field, or email input is visible",
            interval=1.0,
            max_checks=10,  # Increased from 8
        )

    # --- Username field: try multiple descriptions before giving up ---
    _username_descs = [
        "username or email input field",
        "email address text field",
        "username text field",
        "login email input",
        "email input box",
        "first text input on the page",
    ]
    clicked_username = False
    for desc in _username_descs:
        if "Clicked" in find_and_click(desc):
            clicked_username = True
            break
    if not clicked_username:
        return f"Couldn't find the username/email field for {service}. Is the login page visible?"

    time.sleep(0.3)
    pg = _pg()
    pg.hotkey("command", "a")
    time.sleep(0.1)
    _type(creds["username"])

    # --- Password field: explicitly click it rather than rely on Tab alone ---
    _password_descs = [
        "password input field",
        "password text box",
        "enter password field",
        "password field",
    ]
    clicked_pw = False
    for desc in _password_descs:
        if "Clicked" in find_and_click(desc):
            clicked_pw = True
            break
    if not clicked_pw:
        # Fall back to Tab — may work on simple linear forms
        _key("tab")
        time.sleep(0.3)

    pg.hotkey("command", "a")
    time.sleep(0.1)
    _type(creds["password"])
    _key("enter")
    watch_screen(
        "a dashboard, home page, 2FA prompt, or error message is visible",
        interval=1.0,
        max_checks=6,
    )

    verification = verify_action("successful login, dashboard, or home page — not an error or 2FA prompt")

    _2fa_signals = (
        "two-factor", "2fa", "verification code", "authenticator",
        "code sent", "one-time", "totp", "sms code", "confirm your identity",
        "enter the code", "check your phone", "verification", "approve",
        "push notification", "google prompt",
    )
    if any(sig in verification.lower() for sig in _2fa_signals):
        return f"Credentials submitted for {service}. {verification} — What's the code?"

    return f"Login submitted for {service}. {verification}"


def complete_2fa(code):
    """Type a 2FA verification code and submit, then verify the result."""
    import time
    from capabilities.screen_control import type_text as _type, press_key as _key, verify_action
    _type(str(code))
    time.sleep(0.2)
    _key("enter")
    time.sleep(1.5)
    verification = verify_action("successful login or remaining error after 2FA code entry")
    return f"2FA code submitted. {verification}"


def watch_for(description, interval=2, max_checks=10):
    """Watch the screen until a condition is met or timeout."""
    from capabilities.screen_control import watch_screen
    return watch_screen(description, interval=float(interval), max_checks=int(max_checks))


def drag_to(from_description, to_description):
    """Find a UI element and drag it to another location."""
    from capabilities.screen_control import drag_element
    return drag_element(from_description, to_description)


def click_accessible(app_name, element_description):
    """Click a UI element via AppleScript Accessibility API (bypass for automation-blocking apps)."""
    from capabilities.screen_control import click_by_accessibility
    return click_by_accessibility(app_name, element_description)


def start_monitor(description, message_when_met, interval=5, max_wait=300):
    """Start a background screen monitor that alerts via voice when a condition is met."""
    from capabilities.background_monitor import monitor_screen
    return monitor_screen(description, message_when_met, interval=float(interval), max_wait=float(max_wait))


def stop_monitor():
    """Stop all active background screen monitors."""
    from capabilities.background_monitor import stop_monitoring
    return stop_monitoring()


def list_monitors():
    """List all currently running background screen monitors."""
    from capabilities.background_monitor import list_active_monitors
    return list_active_monitors()


def get_my_memories():
    """Return a human-readable summary of everything Iris remembers."""
    from memory import get_memory_summary
    return get_memory_summary()


def list_ui_elements(app_name, element_type="button"):
    """List all UI elements of a specific type in an app's front window."""
    from accessibility import list_ui_elements as _list_ui_elements
    return _list_ui_elements(app_name, element_type)


def click_button(app_name, button_name):
    """Click a named UI button in a native macOS app via Accessibility API."""
    from accessibility import click_button as _click_button
    result = _click_button(app_name, button_name)
    return f"Clicked '{button_name}' in {app_name}." if result else f"Couldn't find '{button_name}' in {app_name}."


def click_menu_item(app_name, menu_name, item_name):
    """Click a menu item in a native macOS app via Accessibility API."""
    from accessibility import click_menu_item as _click_menu_item
    result = _click_menu_item(app_name, menu_name, item_name)
    return f"Clicked {menu_name} > {item_name} in {app_name}." if result else f"Couldn't click {menu_name} > {item_name} in {app_name}."


def set_text_field_by_name(app_name, field_description, text):
    """Set text in a named text field in a native macOS app via Accessibility API."""
    from accessibility import set_text_field_by_name as _set_text_field_by_name
    result = _set_text_field_by_name(app_name, field_description, text)
    return f"Set text in '{field_description}' field." if result else f"Couldn't find '{field_description}' field."


def read_ui_text(app_name):
    """Read all visible text content from a native macOS app's front window."""
    from accessibility import read_ui_text as _read_ui_text
    return _read_ui_text(app_name)


def scroll_down(app_name, amount=3):
    """Scroll down in a native macOS app via Accessibility API."""
    from accessibility import scroll_down as _scroll_down
    _scroll_down(app_name, amount)
    return f"Scrolled down in {app_name}."


def right_click(app_name, element_name):
    """Right-click a named UI element in a native macOS app via Accessibility API."""
    from accessibility import right_click as _right_click
    _right_click(app_name, element_name)
    return f"Right-clicked '{element_name}' in {app_name}."


def chrome_execute_js(script):
    """Execute arbitrary JavaScript in the active Chrome tab."""
    from accessibility import chrome_execute_js as _chrome_execute_js
    return _chrome_execute_js(script)


def chrome_fill_input(selector, value):
    """Fill an input field in Chrome using DOM selector and JavaScript."""
    from accessibility import chrome_fill_input as _chrome_fill_input
    return _chrome_fill_input(selector, value)


def chrome_click_element(selector):
    """Click a DOM element in Chrome using CSS selector and JavaScript."""
    from accessibility import chrome_click_element as _chrome_click_element
    return _chrome_click_element(selector)


def chrome_get_page_text():
    """Get visible text from the current Chrome tab using JavaScript."""
    from accessibility import chrome_get_page_text as _chrome_get_page_text
    return _chrome_get_page_text()


def chrome_get_page_url():
    """Get the current URL of the active Chrome tab."""
    from accessibility import chrome_get_page_url as _chrome_get_page_url
    return _chrome_get_page_url()


def double_click(app_name, element_name):
    """Double-click a named UI element in a native macOS app via Accessibility API."""
    from accessibility import double_click as _double_click
    result = _double_click(app_name, element_name)
    return f"Double-clicked '{element_name}' in {app_name}." if result else f"Couldn't double-click '{element_name}' in {app_name}."


def hover(app_name, element_name):
    """Hover over a named UI element in a native macOS app via Accessibility API."""
    from accessibility import hover as _hover
    result = _hover(app_name, element_name)
    return f"Hovered over '{element_name}' in {app_name}." if result else f"Couldn't hover over '{element_name}' in {app_name}."


def press_hotkey(key, modifiers=None):
    """Press a key combination with modifiers via Accessibility API. Use for keyboard shortcuts like cmd+s, cmd+c, cmd+shift+t. Args: key (single key character), modifiers (list like ['command', 'shift', 'option', 'control'])."""
    from accessibility import press_key as _press_key
    _press_key(key, modifiers)
    # Track when Spotlight is opened so the next command can type into it
    mods = modifiers if isinstance(modifiers, list) else ([modifiers] if modifiers else [])
    if key.lower() in ("space", " ") and "command" in [m.lower() for m in mods]:
        try:
            from tool_runtime import _spotlight_open
            _spotlight_open.set()
        except Exception:
            pass
    return f"Pressed hotkey: {modifiers} + {key}." if modifiers else f"Pressed key: {key}."


def spotlight_search(query):
    """Type a search query into the currently open Spotlight (or search field) and press Return to open the top result. Args: query (what to search for)."""
    import time
    from capabilities.screen_control import type_text as _type_text
    from accessibility import press_key as _press_key
    time.sleep(0.4)  # wait for Spotlight to finish animating open
    _type_text(query)
    time.sleep(0.7)  # wait for search results to populate
    _press_key("return")
    return f"Searched Spotlight for '{query}' and opened the top result."


def perform_ui_action(action, target, context=None):
    """Execute a UI action using an automatic strategy ladder (DOM → Accessibility → shortcuts → OCR → vision). This tool automatically chooses the best control method. Args: action (click, type, menu, drag, submit, verify), target (button name, selector, field description), context (optional dict with app_name, selector, text/value)."""
    from dataclasses import asdict
    from capabilities.ui_action_engine import perform_ui_action as _perform_ui_action
    result = _perform_ui_action(action, target, context or {})
    payload = asdict(result)
    if result.ok:
        payload["summary"] = f"{action.capitalize()} '{target}' using {result.method} (confidence: {result.confidence:.0%})."
    else:
        payload["summary"] = f"Failed to {action} '{target}': {result.error_message or 'All strategies failed'}."
    return payload


def execute_screen_task(goal, app_hint=None, max_steps=8):
    """Execute a multi-step screen goal using a closed observe→act→verify→recover loop. Use for complex UI tasks that require multiple steps, like 'open Gmail and click Compose', 'log me into X', or 'open settings and enable dark mode'. Args: goal (plain-English task description), app_hint (optional app name to focus on), max_steps (step budget, default 8)."""
    from dataclasses import asdict
    from capabilities.computer_use import execute_screen_task as _execute_screen_task
    result = _execute_screen_task(goal, app_hint=app_hint, max_steps=max_steps)
    payload = asdict(result)
    payload["summary"] = result.to_summary()
    return payload


def set_timer(duration_minutes: float = None, duration_seconds: float = None, label: str = ""):
    from capabilities.timer import set_timer as _set_timer
    total_seconds = 0
    if duration_minutes:
        total_seconds += duration_minutes * 60
    if duration_seconds:
        total_seconds += duration_seconds
    if total_seconds <= 0:
        return "Please specify a duration for the timer."
    return _set_timer(total_seconds, label=label)


def cancel_timer(label: str = ""):
    from capabilities.timer import cancel_timer as _cancel_timer
    return _cancel_timer(label)


def get_timers():
    from capabilities.timer import get_timers as _get_timers
    return _get_timers()


# ── App Adapter tools ─────────────────────────────────────────────────────────

def chrome_click_text(text):
    """Click a visible button or link in Chrome by its text label. Prefers JavaScript DOM over pixel clicking — works even when CSS selectors are unknown. Use when you know the text on a button/link but not its selector. Args: text (visible label of the element to click)."""
    from capabilities.apps.chrome_adapter import ChromeAdapter
    return ChromeAdapter().click_text(text)


def chrome_fill_by_placeholder(placeholder, value):
    """Fill a browser input field by its placeholder text or aria-label. More robust than CSS selectors when the exact selector is unknown. Args: placeholder (placeholder text or label of the field), value (text to enter)."""
    from capabilities.apps.chrome_adapter import ChromeAdapter
    return ChromeAdapter().fill_input_by_placeholder(placeholder, value)


def chrome_wait_for_load():
    """Wait until the current Chrome page has fully loaded (document.readyState = complete). Use after navigating to a URL before attempting to interact with page elements."""
    from capabilities.apps.chrome_adapter import ChromeAdapter
    ready = ChromeAdapter().wait_for_load()
    return "Page fully loaded." if ready else "Page did not finish loading within timeout."


def chrome_get_state():
    """Return the current Chrome tab's URL, title, and ready state as a structured dict. Use to confirm navigation succeeded or to read the current page identity."""
    from capabilities.apps.chrome_adapter import ChromeAdapter
    state = ChromeAdapter().get_state()
    return f"URL: {state.get('url', '?')} | Title: {state.get('title', '?')} | Ready: {state.get('ready', '?')}"


def finder_navigate(path):
    """Open a specific folder path in Finder. Args: path (absolute or ~ path, e.g. '~/Downloads' or '/Users/user/Documents')."""
    from capabilities.apps.finder_adapter import FinderAdapter
    return FinderAdapter().navigate(path)


def finder_open_item(name):
    """Open (double-click) a file or folder by name in the frontmost Finder window. Args: name (file or folder name, partial match ok)."""
    from capabilities.apps.finder_adapter import FinderAdapter
    return FinderAdapter().open_item(name)


def finder_list_items():
    """List files and folders in the frontmost Finder window. Use to see what's in the current directory before selecting or opening items."""
    from capabilities.apps.finder_adapter import FinderAdapter
    return FinderAdapter().list_items()


def settings_open_pane(pane_name):
    """Open a specific System Settings pane directly. Args: pane_name (e.g. 'Bluetooth', 'Display', 'Notifications', 'Privacy', 'Network', 'Sound', 'Appearance', 'Battery', 'Focus'). Prefers the direct URL scheme over searching for maximum reliability."""
    from capabilities.apps.settings_adapter import SettingsAdapter
    return SettingsAdapter().open_pane(pane_name)


def settings_toggle_switch(label):
    """Toggle a named switch or checkbox in System Settings via Accessibility API. Args: label (text label of the switch, e.g. 'Bluetooth', 'AirDrop', 'Allow Notifications'). Must have the correct System Settings pane already open."""
    from capabilities.apps.settings_adapter import SettingsAdapter
    return SettingsAdapter().toggle_switch(label)


def cancel_screen_task():
    """Cancel the currently running screen task (execute_screen_task). Use when the user says 'stop', 'cancel', 'never mind', 'abort', or 'stop what you're doing' while a multi-step task is in progress. Returns a confirmation message."""
    from capabilities.screen_state import interrupt_session
    return interrupt_session()
