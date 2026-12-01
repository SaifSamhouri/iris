import subprocess
import os
import re as _re
import json
import difflib
import requests
from dotenv import load_dotenv
from privacy_utils import redact_text

load_dotenv()

deepseek_api_key = os.getenv("DEEPSEEK_API_KEY")

def run_applescript(script):
    try:
        result = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True,
            text=True,
            timeout=10
        )
        return result.stdout.strip()
    except Exception as e:
        return f"Error: {e}"

def run_terminal_command(command):
    try:
        result = subprocess.run(
            ["bash", "-c", command],   # bash, not sh — required for heredoc chaining
            capture_output=True,
            text=True,
            timeout=30
        )
        return result.stdout.strip() or result.stderr.strip()
    except Exception as e:
        return f"Error: {e}"

def hardcoded_action(user_message):
    msg = user_message.lower()

    # Screenshot
    if "screenshot" in msg:
        if "download" in msg:
            path = os.path.expanduser("~/Downloads/iris_screenshot.png")
        else:
            path = os.path.expanduser("~/Desktop/iris_screenshot.png")
        subprocess.run(["screencapture", "-x", path])
        return f"Screenshot saved to {path}"

    # Battery
    if "battery" in msg:
        import re as _re
        result = subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True)
        raw = result.stdout.strip()
        pct = _re.search(r'(\d+)%', raw)
        time_left = _re.search(r'(\d+:\d+) remaining', raw)
        charging = "charging" in raw.lower() and "discharging" not in raw.lower()
        if pct:
            pct_val = int(pct.group(1))
            if pct_val == 100:
                return "100% — fully charged."
            info = f"{pct_val}% — "
            if charging:
                info += "charging"
                if time_left:
                    info += f", {time_left.group(1)} until full"
            else:
                info += "on battery"
                if time_left:
                    info += f", {time_left.group(1)} remaining"
            return info
        return "Battery info unavailable"

    # Volume
    if "volume" in msg or "mute" in msg or "unmute" in msg:
        current_str = run_applescript("output volume of (get volume settings)")
        try:
            current = int(current_str.strip())
        except:
            current = 50

        if "unmute" in msg or ("mute" in msg and ("off" in msg or "disable" in msg)):
            run_applescript("set volume output muted false")
            return "Unmuted."
        elif "mute" in msg:
            run_applescript("set volume output muted true")
            return "Muted."
        elif "max" in msg or "full" in msg or "all the way up" in msg:
            run_applescript("set volume output volume 100")
            return "Volume at max."
        elif "up" in msg or "louder" in msg or "higher" in msg or "increase" in msg or "raise" in msg:
            import re as _re
            num = _re.search(r'(\d+)', msg)
            step = int(num.group(1)) if num else 15
            new_vol = min(100, current + step)
            run_applescript(f"set volume output volume {new_vol}")
            return f"Volume up to {new_vol}."
        elif "down" in msg or "lower" in msg or "quieter" in msg or "decrease" in msg or "reduce" in msg:
            import re as _re
            num = _re.search(r'(\d+)', msg)
            step = int(num.group(1)) if num else 15
            new_vol = max(0, current - step)
            run_applescript(f"set volume output volume {new_vol}")
            return f"Volume down to {new_vol}."
        elif "set" in msg or "percent" in msg or "%" in msg:
            import re as _re
            num = _re.search(r'(\d+)', msg)
            if num:
                new_vol = max(0, min(100, int(num.group(1))))
                run_applescript(f"set volume output volume {new_vol}")
                return f"Volume set to {new_vol}."
        else:
            return f"Volume is at {current}."

    # WiFi
    if "wifi" in msg or "internet" in msg:
        if "off" in msg or "disable" in msg:
            run_terminal_command("networksetup -setairportpower airport off")
            return "WiFi turned off"
        elif "on" in msg or "enable" in msg:
            run_terminal_command("networksetup -setairportpower airport on")
            return "WiFi turned on"

    # IP address
    if "ip address" in msg:
        result = run_terminal_command("curl -s ifconfig.me")
        return f"Your IP address is {result}"

    # Empty trash
    if "empty" in msg and "trash" in msg:
        run_applescript('tell application "Finder" to empty trash')
        return "Trash emptied"

    # Apple Music controls
    if any(word in msg for word in ["music", "song", "play", "pause", "skip", "next track", "previous track"]):
        if ("pause" in msg or "stop" in msg) and "play" not in msg:
            run_applescript('tell application "Music" to pause')
            return "Music paused."
        elif "next" in msg or "skip" in msg:
            run_applescript('tell application "Music" to next track')
            import time
            time.sleep(1)
            track = run_applescript('tell application "Music" to get name of current track')
            artist = run_applescript('tell application "Music" to get artist of current track')
            return f"Skipped. Now playing {track} by {artist}."
        elif "previous" in msg or "back" in msg:
            run_applescript('tell application "Music" to previous track')
            import time
            time.sleep(1)
            track = run_applescript('tell application "Music" to get name of current track')
            artist = run_applescript('tell application "Music" to get artist of current track')
            return f"Previous track. Now playing {track} by {artist}."
        elif "what" in msg and ("playing" in msg or "song" in msg):
            track = run_applescript('tell application "Music" to get name of current track')
            artist = run_applescript('tell application "Music" to get artist of current track')
            if track:
                return f"Now playing {track} by {artist}."
            else:
                return "Nothing is playing right now."
        elif "shuffle" in msg:
            run_applescript('tell application "Music" to set shuffle enabled to true')
            run_applescript('tell application "Music" to play')
            return "Shuffle enabled and playing."
        elif "play" in msg:
            song_name = msg.replace("play", "").replace("on apple music", "").replace("apple music", "").replace("music", "").strip()
            if song_name:
                safe_name = song_name.replace('"', '\\"')
                script = f'''
                tell application "Music"
                    activate
                    set found to false
                    repeat with t in tracks of library playlist 1
                        if (get name of t) contains "{safe_name}" then
                            play t
                            set found to true
                            exit repeat
                        end if
                    end repeat
                    if not found then
                        play
                    end if
                end tell
                '''
                run_applescript(script)
                import time
                time.sleep(2)
                track = run_applescript('tell application "Music" to get name of current track')
                artist = run_applescript('tell application "Music" to get artist of current track')
                if track:
                    return f"Playing {track} by {artist} on Apple Music."
                else:
                    return "Apple Music is now playing."
            else:
                run_applescript('tell application "Music" to play')
                import time
                time.sleep(1)
                track = run_applescript('tell application "Music" to get name of current track')
                artist = run_applescript('tell application "Music" to get artist of current track')
                if track:
                    return f"Playing {track} by {artist} on Apple Music."
                else:
                    return "Apple Music is now playing."

    # Clipboard
    if "clipboard" in msg:
        if "what" in msg or "read" in msg:
            result = run_terminal_command("pbpaste")
            return f"Clipboard contains: {result}"
        elif "clear" in msg:
            run_terminal_command("echo '' | pbcopy")
            return "Clipboard cleared"

    # Notifications
    if "notify" in msg or ("remind me" in msg and "calendar" not in msg):
        message = user_message.replace("notify me", "").replace("send me a notification", "").replace("remind me", "").strip()
        safe_message = message.replace('"', '\\"')
        script = f'display notification "{safe_message}" with title "Iris"'
        run_applescript(script)
        return f"Notification sent: {message}"

    # Email
    if "email" in msg or "mail" in msg:
        if "open" in msg:
            run_applescript('tell application "Mail" to activate')
            return "Mail opened"
        elif "check" in msg or "unread" in msg:
            script = '''
            tell application "Mail"
                set unreadCount to unread count of inbox
                return unreadCount & " unread emails"
            end tell
            '''
            result = run_applescript(script)
            return result

    # Lock screen
    if "lock" in msg and "screen" in msg:
        run_applescript('tell application "System Events" to keystroke "q" using {control down, command down}')
        return "Screen locked"

    # Sleep
    if "sleep" in msg and "mac" in msg:
        run_applescript('tell application "System Events" to sleep')
        return "Mac going to sleep"

    # Restart
    if "restart" in msg and "mac" in msg:
        run_applescript('tell application "System Events" to restart')
        return "Restarting"

    # Shutdown
    if "shut down" in msg and "mac" in msg:
        run_applescript('tell application "System Events" to shut down')
        return "Shutting down"

    return None

def generate_mac_command(user_request):
    safe_request, _ = redact_text(user_request)
    prompt = f"""You are a macOS automation expert. Generate the exact command to fulfill this request.

User request: {safe_request}

Respond in this EXACT plain-text format — no JSON, no markdown fences, no backticks:

TYPE: terminal
IS_MAC: true
CMD:
<the full command here>

Rules for IS_MAC:
- true for: opening apps, websites, file/folder operations, writing files, running scripts, system settings
- false for: pure conversation, opinions, knowledge questions (Iris answers those with words)

Rules for TYPE:
- terminal for shell/bash commands
- applescript for AppleScript

Rules for CMD:
- Opening websites: tell application "Google Chrome" to open location "URL"
- Opening apps: tell application "AppName" to activate
- Creating folders: mkdir -p /Users/$USER/Desktop/FolderName
- Writing files — ALWAYS use cat heredoc, NEVER python3 -c (avoids quoting issues):
    mkdir -p /Users/$USER/Desktop/folder
    cat > /Users/$USER/Desktop/folder/file.cpp << 'IRIS_EOF'
    #include <iostream>
    int main() {{
        return 0;
    }}
    IRIS_EOF
- Multiple files: use a SEPARATE cat heredoc block per file, each on its own line (NOT chained with &&). mkdir once at the top, then one cat block per file:
    mkdir -p /Users/$USER/Desktop/folder
    cat > /Users/$USER/Desktop/folder/A.hpp << 'IRIS_EOF'
    // header content
    IRIS_EOF
    cat > /Users/$USER/Desktop/folder/A.cpp << 'IRIS_EOF'
    // implementation content
    IRIS_EOF
- Moving/copying/renaming: mv/cp with full paths
- Deleting: rm -rf with full paths
- Use /Users/$USER (not ~) so paths always resolve correctly
- CRITICAL: Use the EXACT folder name as spoken — every word, no truncation. "blueprint folder" → /Users/$USER/Desktop/blueprint\\ folder (not "blueprint", not "blueprint_folder")
- ALWAYS include /Desktop/ in the path for Desktop items, even if the user just says "inside X" without repeating "on my desktop"
- NEVER convert spaces to underscores in folder names. Use backslash-escaped spaces.
- NEVER use display dialog, display alert, or UI popups
- NEVER trigger Siri
- Write real, complete, working code matching the request
- Use single quotes inside AppleScript strings
"""

    response = requests.post(
        "https://api.deepseek.com/chat/completions",
        headers={
            "Authorization": f"Bearer {deepseek_api_key}",
            "Content-Type": "application/json"
        },
        json={
            "model": "deepseek-chat",
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": 2000
        },
        timeout=30
    )
    return response.json()["choices"][0]["message"]["content"].strip()


def _parse_mac_response(raw):
    """Parse the TYPE/IS_MAC/CMD plain-text response."""
    # Strip markdown fences if model added them anyway
    if "```" in raw:
        parts = raw.split("```")
        raw = parts[1] if len(parts) > 1 else raw
        if raw.startswith(("bash", "applescript", "sh")):
            raw = raw.split("\n", 1)[1] if "\n" in raw else raw

    cmd_type = "terminal"
    is_mac = True
    cmd_lines = []
    in_cmd = False

    for line in raw.split("\n"):
        if not in_cmd:
            stripped = line.strip()
            upper = stripped.upper()
            if upper.startswith("TYPE:"):
                val = stripped[5:].strip().lower()
                cmd_type = "applescript" if "applescript" in val else "terminal"
            elif upper.startswith("IS_MAC:"):
                val = stripped[7:].strip().lower()
                is_mac = val != "false"
            elif upper.startswith("CMD:"):
                in_cmd = True
                rest = stripped[4:].strip()
                if rest:
                    cmd_lines.append(rest)
        else:
            cmd_lines.append(line)

    command = "\n".join(cmd_lines).strip()
    return {"type": cmd_type, "is_mac_command": is_mac, "command": command}


def _resolve_fuzzy_paths(command):
    """
    Fix paths in a shell command where folder names don't exactly match what's on disk.
    Most common case: DeepSeek uses 'forgetful_vector' but the folder is 'forgetful vector'.
    Walks each path segment; if it doesn't exist, tries underscore↔space swap and fuzzy matching.
    Only fixes intermediate segments — never the final filename (which may not exist yet).
    """
    user = os.environ.get("USER", "")
    home = f"/Users/{user}"

    # Expand $USER/$HOME so os.path.exists works, keep a map for substitution
    expanded = command.replace("$USER", user).replace("$HOME", home)

    # Normalize double-quoted paths like "/Users/user/blueprint folder/file"
    # into backslash-escaped form so the regex handles them uniformly
    def _dequote_path(match):
        inner = match.group(1)
        return inner.replace(" ", "\\ ")

    expanded = _re.sub(r'"(/Users/' + _re.escape(user) + r'[^"]*)"', _dequote_path, expanded)

    # Match /Users/username/... paths, allowing backslash-escaped spaces in segments
    # Exclude quotes so a trailing " from double-quoted shell paths isn't consumed
    path_re = _re.compile(
        r"/Users/" + _re.escape(user) + r"""(?:/(?:[^\s/"'<>&|;\\]|\\[ ])*)*"""
    )

    substitutions = {}  # expanded_original → fixed_expanded

    for m in path_re.finditer(expanded):
        raw = m.group(0)                        # e.g. /Users/saif/Desktop/forgetful_vector
        unescaped = raw.replace("\\ ", " ")     # treat backslash-space as actual space

        parts = unescaped.split("/")            # ['', 'Users', 'saif', 'Desktop', 'forgetful_vector']
        current = "/"
        resolved = []
        changed = False

        for i, part in enumerate(parts):
            if not part:
                resolved.append(part)
                continue

            candidate = os.path.join(current, part)
            is_last = (i == len(parts) - 1)
            # Final segment with a file extension = new file being created → never remap it
            is_new_file = is_last and bool(_re.search(r'\.\w{1,6}$', part))

            if os.path.exists(candidate) or is_new_file:
                # Exact match, or it's a filename being created — keep as-is
                resolved.append(part)
                current = os.path.join(current, part)
            else:
                # Doesn't exist — try to find the real directory name
                found = None
                try:
                    entries = os.listdir(current)

                    # 1. underscore → space
                    space_ver = part.replace("_", " ")
                    if space_ver in entries:
                        found = space_ver

                    # 2. space → underscore
                    if not found:
                        under_ver = part.replace(" ", "_")
                        if under_ver in entries:
                            found = under_ver

                    # 3. word-boundary prefix match — catches DeepSeek truncating
                    #    "iris e2e folder" → "iris e2e".  Only matches on word
                    #    boundaries (segment followed by space) to avoid false
                    #    positives like "project" → "project17".
                    if not found:
                        part_lower = part.lower()
                        wb_prefix = [e for e in entries
                                     if e.lower().startswith(part_lower + " ")
                                     or e.lower().startswith(part_lower + "_")]
                        if len(wb_prefix) == 1:
                            found = wb_prefix[0]
                        elif len(wb_prefix) > 1:
                            # Ambiguous — pick the highest similarity
                            best = max(wb_prefix, key=lambda e: difflib.SequenceMatcher(None, part.lower(), e.lower()).ratio())
                            found = best

                    # 4. fuzzy match (catches minor typos / case differences)
                    if not found:
                        close = difflib.get_close_matches(part, entries, n=1, cutoff=0.90)
                        if close:
                            found = close[0]

                    # 5. Missing Desktop prefix — DeepSeek often omits ~/Desktop/ when
                    #    user said "in X" without repeating "on my desktop".
                    #    If still not found and we're in home dir, check Desktop.
                    if not found and current == home:
                        desktop = os.path.join(home, "Desktop")
                        try:
                            desk_entries = os.listdir(desktop)
                            part_lower = part.lower()
                            desk_found = None

                            if part in desk_entries:
                                desk_found = part
                            elif part.replace("_", " ") in desk_entries:
                                desk_found = part.replace("_", " ")
                            elif part.replace(" ", "_") in desk_entries:
                                desk_found = part.replace(" ", "_")
                            else:
                                # word-boundary prefix
                                wb = [e for e in desk_entries
                                      if e.lower().startswith(part_lower + " ")
                                      or e.lower().startswith(part_lower + "_")]
                                if len(wb) == 1:
                                    desk_found = wb[0]
                                elif len(wb) > 1:
                                    desk_found = max(wb, key=lambda e: difflib.SequenceMatcher(None, part_lower, e.lower()).ratio())
                                else:
                                    cl = difflib.get_close_matches(part, desk_entries, n=1, cutoff=0.90)
                                    if cl:
                                        desk_found = cl[0]

                            if desk_found:
                                # Insert Desktop segment before the matched entry
                                resolved.append("Desktop")
                                current = desktop
                                found = desk_found
                                changed = True
                        except Exception:
                            pass

                except Exception:
                    pass

                if found:
                    resolved.append(found)
                    current = os.path.join(current, found)
                    changed = True
                else:
                    resolved.append(part)
                    current = candidate

        if changed:
            fixed_unescaped = "/".join(resolved)
            # Re-escape spaces so the shell command stays valid
            fixed_escaped = fixed_unescaped.replace(" ", "\\ ")
            orig_escaped = raw.replace(" ", "\\ ")   # original may or may not have escapes
            substitutions[raw] = fixed_escaped
            substitutions[orig_escaped] = fixed_escaped

    result = expanded
    for orig, fixed in substitutions.items():
        result = result.replace(orig, fixed)

    return result


# Mac-action signal words — if none of these are present, skip the AI call
MAC_SIGNALS = [
    "open", "launch", "start", "close", "quit", "exit",
    "send", "message", "text", "imessage",
    "website", "go to", "navigate", "browse",
    "file", "folder", "directory", "desktop", "downloads", "documents",
    "brightness", "dark mode", "light mode", "appearance",
    "bluetooth", "airdrop", "hotspot", "airplay",
    "screenshot", "screen record", "capture",
    "create", "make", "build", "write", "generate", "code",
    "delete", "remove", "move", "copy", "rename", "duplicate",
    "install", "run", "execute", "script",
    "finder", "terminal", "xcode", "vscode", "vs code",
    "note", "draft", "save",
    "show", "hide", "minimize", "maximize", "fullscreen",
    "tab", "window", "new window",
]

# Commands that belong to other handlers — mac_control must not intercept these
MAC_EXCLUSIONS = [
    "calendar", "appointment", "meeting", "schedule",
    "reminder", "remind me",
    "create a note", "make a note", "add a note", "note called", "note titled",
    "last message", "read my message", "read message", "message from",
    "breakdown", "what were they", "talking about", "said in", "catch me up",
    "saying on messages", "saying in messages",
    "send a text", "send another text", "send a message to", "send message to",
    "text bro", "text mom", "text dad", "hit bro", "hit mom", "hit dad",
    "shoot bro", "shoot mom", "apology", "apologize", "saying i'm", "saying im",
    "homekit",
    "gmail", "outlook",
    "discord", "linkedin",
    "weather", "forecast",
    "do not disturb", "dnd", "focus mode",
    # System monitoring — use specific phrases, NOT bare words like "storage"
    "running slow", "running low", "lagging", "slow mac", "is my mac slow",
    "how slow", "disk space", "free storage", "storage space", "how much storage",
    "check ram", "check cpu", "check memory",
]

def _has_delete_intent(message):
    """
    True only when the message is an imperative delete command, not a past-tense
    conversational mention like 'i deleted that' or 'you deleted it'.
    """
    ml = message.lower()
    # Past-tense or first-person mentions — not a command
    _conversational = [
        "i deleted", "i removed", "i erased", "i trashed",
        "you deleted", "you removed", "you erased",
        "was deleted", "was removed", "got deleted", "got removed",
        "already deleted", "already removed",
    ]
    if any(p in ml for p in _conversational):
        return False
    # Imperative delete signals
    _imperative = [
        "delete ", "remove ", "erase ", "trash ", "get rid of",
        "wipe ", "clear out", "throw away", "rm ",
    ]
    return any(w in ml for w in _imperative)


def _fix_empty_heredocs(command):
    """
    Replace empty heredoc blocks (nothing between << 'IRIS_EOF' and IRIS_EOF)
    with a minimal placeholder so the file is created with at least a comment.
    Also infers a language-appropriate template from the filename.
    """
    import re as _re2

    def _template_for(filename):
        ext = filename.rsplit('.', 1)[-1].lower() if '.' in filename else ''
        templates = {
            'py':   '# Python file\n',
            'cpp':  '#include <iostream>\n\nint main() {\n    return 0;\n}\n',
            'hpp':  '#pragma once\n',
            'h':    '#pragma once\n',
            'js':   '// JavaScript file\n',
            'ts':   '// TypeScript file\n',
            'html': '<!DOCTYPE html>\n<html>\n<body>\n</body>\n</html>\n',
            'css':  '/* CSS file */\n',
            'txt':  '',
        }
        return templates.get(ext, '# file\n')

    # Match heredoc blocks: cat > /path/to/file << 'IRIS_EOF'\n<content>\nIRIS_EOF
    pattern = _re2.compile(
        r"(cat\s+>\s+(/\S+|\S+)\s+<<\s+'IRIS_EOF'\n)([ \t]*\n)(IRIS_EOF)",
        _re2.MULTILINE
    )

    def replacer(m):
        cat_line = m.group(1)
        filepath = m.group(2).replace('\\ ', ' ')
        filename = os.path.basename(filepath)
        template = _template_for(filename)
        return f"{cat_line}{template}{m.group(4)}"

    return pattern.sub(replacer, command)


def _is_safe_mac_terminal_command(command):
    lowered = command.lower()
    dangerous = [
        r"\bsudo\b",
        r"\brm\s+-rf?\b",
        r"\bmkfs\b",
        r"\bmkfs\.[a-z0-9]+\b",
        r"\bdd\b",
        r"\bdiskutil\b",
        r"\bshutdown\b",
        r"\breboot\b",
        r"\bhalt\b",
        r"\bkillall\b",
        r"\bpkill\b",
        r"\blaunchctl\b",
        r"\bcsrutil\b",
        r"\bnvram\b",
    ]
    if any(_re.search(pat, lowered) for pat in dangerous):
        return False, "blocked potentially destructive command"
    if _re.search(r">\s*/(system|library|applications|usr|bin|sbin|etc)\b", lowered):
        return False, "blocked writes to system directories"
    return True, ""


def mac_action(user_message):
    try:
        # Step 1: Try hardcoded actions first (fast, no API call)
        hardcoded = hardcoded_action(user_message)
        if hardcoded:
            return hardcoded

        # Step 2: Check if message has any Mac-action signal words
        msg_lower = user_message.lower()

        # Don't intercept commands that belong to other handlers
        if any(excl in msg_lower for excl in MAC_EXCLUSIONS):
            return None

        # Don't intercept iMessage sends
        import re as _re
        # Strip punctuation for pattern matching
        msg_clean = _re.sub(r'[^\w\s]', ' ', msg_lower)
        if _re.search(r'\btext\s+\w+\s+saying\b', msg_clean):
            return None
        if _re.search(r'\bhit\s+\w+\s+up\b', msg_clean):
            return None
        if _re.search(r'\bsend\s+\w+\s+(something|a|an)\b', msg_clean):
            return None
        if _re.search(r'\bsend\s+(him|her|them|bro|mom|dad|sis)\b', msg_clean):
            return None

        has_signal = any(signal in msg_lower for signal in MAC_SIGNALS)
        if not has_signal:
            return None

        # Step 3: Let AI decide and generate the command
        result = generate_mac_command(user_message)
        data = _parse_mac_response(result)

        if not data.get("is_mac_command"):
            return None

        command = data.get("command", "")
        cmd_type = data.get("type", "terminal")

        if not command:
            return None

        # Fix paths where DeepSeek used underscores instead of spaces (or vice versa)
        if cmd_type == "terminal":
            command = _resolve_fuzzy_paths(command)
            command = _fix_empty_heredocs(command)
            # Safety: block rm -rf unless message has explicit delete intent
            if _re.search(r'\brm\s+-rf?\b', command) and not _has_delete_intent(user_message):
                print("[Mac control] Blocked rm -rf — no delete intent in message")
                return "For safety, I won't run delete commands unless you explicitly ask me to delete files."
            ok, reason = _is_safe_mac_terminal_command(command)
            if not ok:
                print(f"[Mac control] Blocked command: {reason}")
                return "For safety, I won't run that command automatically."

        print(f"[Iris executing: {command}]")

        if cmd_type == "applescript":
            output = run_applescript(command)
        else:
            output = run_terminal_command(command)

        return output if output else "Done."

    except requests.exceptions.Timeout:
        print("[Mac control error: DeepSeek timed out]")
        return "MAC_TIMEOUT"
    except Exception as e:
        print(f"[Mac control error: {e}]")
        return None
