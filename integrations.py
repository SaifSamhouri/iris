import subprocess
import json
import threading
from datetime import datetime, timedelta

from capabilities.common import safe_groq_completion

def _warm_reminders():
    """Launch Reminders.app silently in the background so it's ready when needed."""
    try:
        subprocess.run(
            ["osascript", "-e", 'tell application "Reminders" to activate'],
            capture_output=True, timeout=10
        )
    except Exception:
        pass

# Pre-launch on import so the app is warm before any reminders_action call
threading.Thread(target=_warm_reminders, daemon=True).start()

def run_applescript(script):
    try:
        result = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True,
            text=True,
            timeout=15
        )
        return result.stdout.strip()
    except Exception as e:
        return f"Error: {e}"

# ─────────────────────────────────────────
# REMINDERS
# ─────────────────────────────────────────

def parse_reminder_from_message(user_message):
    now = datetime.now()
    tomorrow = now + timedelta(days=1)
    prompt = f"""Extract reminder details from this message.

Today is {now.strftime("%A, %B %d, %Y %I:%M %p")}. Tomorrow is {tomorrow.strftime("%A, %B %d, %Y")}.

Message: "{user_message}"

Respond with ONLY a JSON object:
{{
    "title": "reminder text or null",
    "date": "Month DD, YYYY or null",
    "time": "H:MM AM/PM or null",
    "list": "Reminders"
}}

Rules:
- title is what to be reminded about
- date/time is when — if only a time is given with no date, assume today
- If "tomorrow" use {tomorrow.strftime("%B %d, %Y")}
- If no specific time, set time to null
- If title cannot be determined, set to null
"""
    response = safe_groq_completion(
        model="llama-3.1-8b-instant",
        messages=[{"role": "user", "content": prompt}],
        max_tokens=150,
    )
    content = response.choices[0].message.content.strip()
    if "```" in content:
        content = content.split("```")[1]
        if content.startswith("json"):
            content = content[4:]
    return json.loads(content.strip().strip("`"))

def add_reminder(title, date_str=None, time_str=None, list_name="Reminders"):
    safe_title = title.replace('"', '\\"')
    if date_str and time_str:
        due = f"{date_str} {time_str}"
        script = f'''
        tell application "Reminders"
            tell list "{list_name}"
                set r to make new reminder with properties {{name:"{safe_title}", due date:date "{due}"}}
            end tell
        end tell
        '''
    elif date_str:
        script = f'''
        tell application "Reminders"
            tell list "{list_name}"
                set r to make new reminder with properties {{name:"{safe_title}", due date:date "{date_str}"}}
            end tell
        end tell
        '''
    else:
        script = f'''
        tell application "Reminders"
            tell list "{list_name}"
                make new reminder with properties {{name:"{safe_title}"}}
            end tell
        end tell
        '''
    run_applescript(script)
    time_part = f" at {time_str}" if time_str else ""
    date_part = f" on {date_str}" if date_str else ""
    return f"Reminder set: '{title}'{date_part}{time_part}."

def get_reminders(window_hours=None):
    """
    window_hours=None  → all pending reminders (with due dates shown)
    window_hours=N     → only reminders due within the next N hours
    """
    if window_hours is not None:
        seconds = int(window_hours * 3600)
        label = "today" if window_hours <= 24 else f"next {int(window_hours)} hours"
        script = f'''
        tell application "Reminders"
            set output to ""
            set rightNow to current date
            set cutoff to rightNow + {seconds}
            repeat with r in (reminders whose completed is false)
                try
                    set dueDate to due date of r
                    if dueDate >= rightNow and dueDate <= cutoff then
                        set output to output & name of r & " (due: " & (dueDate as string) & ")" & "\\n"
                    end if
                end try
            end repeat
            if output is "" then
                return "No reminders due {label}"
            else
                return output
            end if
        end tell
        '''
    else:
        script = '''
        tell application "Reminders"
            set output to ""
            repeat with r in (reminders whose completed is false)
                try
                    set dueDate to due date of r
                    set output to output & name of r & " (due: " & (dueDate as string) & ")" & "\n"
                on error
                    set output to output & name of r & " (no due date)" & "\n"
                end try
            end repeat
            if output is "" then
                return "No pending reminders"
            else
                return output
            end if
        end tell
        '''
    return run_applescript(script)

def complete_reminder(title):
    safe_title = title.replace('"', '\\"')
    script = f'''
    tell application "Reminders"
        repeat with r in (reminders whose completed is false)
            if name of r contains "{safe_title}" then
                set completed of r to true
                return "Done"
            end if
        end repeat
        return "Not found"
    end tell
    '''
    result = run_applescript(script)
    if result == "Done":
        return f"Marked '{title}' as complete."
    return f"Couldn't find a reminder matching '{title}'."

def reminders_action(user_message):
    msg = user_message.lower()

    reminder_keywords = ["remind", "reminder", "reminders", "don't let me forget", "don't forget"]
    if not any(kw in msg for kw in reminder_keywords):
        return None

    if any(w in msg for w in ["done", "complete", "finished", "mark"]):
        words = msg
        for w in ["mark", "complete", "done", "finished", "reminder", "as"]:
            words = words.replace(w, "")
        return complete_reminder(words.strip())

    if any(w in msg for w in ["what", "show", "list", "pending", "do i have"]):
        # Narrow time-window queries are faster — only scan what's needed
        if any(w in msg for w in ["today", "due today", "next 24", "24 hours", "this morning", "tonight"]):
            return get_reminders(window_hours=24)
        if any(w in msg for w in ["this week", "next 7", "7 days", "week"]):
            return get_reminders(window_hours=168)
        if any(w in msg for w in ["next hour", "in an hour", "within the hour"]):
            return get_reminders(window_hours=1)
        return get_reminders()

    # Default: try to create a reminder
    try:
        parsed = parse_reminder_from_message(user_message)
        if not parsed.get("title"):
            return "NEEDS_REMINDER_DETAILS"
        return add_reminder(
            title=parsed["title"],
            date_str=parsed.get("date"),
            time_str=parsed.get("time"),
            list_name=parsed.get("list", "Reminders")
        )
    except Exception as e:
        print(f"[Reminders error: {e}]")
        return "NEEDS_REMINDER_DETAILS"


# ─────────────────────────────────────────
# NOTES
# ─────────────────────────────────────────

def create_note(title, body="", folder="Notes"):
    safe_title = title.replace('"', '\\"')
    safe_body = body.replace('"', '\\"')
    script = f'''
    tell application "Notes"
        tell folder "{folder}"
            make new note with properties {{name:"{safe_title}", body:"{safe_body}"}}
        end tell
    end tell
    '''
    run_applescript(script)
    return f"Note '{title}' created."

def append_to_note(title, content):
    safe_title = title.replace('"', '\\"')
    safe_content = content.replace('"', '\\"')
    script = f'''
    tell application "Notes"
        set matchNote to null
        repeat with n in notes
            if name of n contains "{safe_title}" then
                set matchNote to n
                exit repeat
            end if
        end repeat
        if matchNote is not null then
            set body of matchNote to (body of matchNote) & "\n{safe_content}"
            return "Appended"
        else
            return "Not found"
        end if
    end tell
    '''
    result = run_applescript(script)
    if result == "Appended":
        return f"Added to '{title}'."
    return f"No note found called '{title}'. Want me to create it?"

def get_note(title):
    safe_title = title.replace('"', '\\"')
    script = f'''
    tell application "Notes"
        repeat with n in notes
            if name of n contains "{safe_title}" then
                return body of n
            end if
        end repeat
        return "Not found"
    end tell
    '''
    result = run_applescript(script)
    if result == "Not found":
        return f"No note found called '{title}'."
    return result

def list_notes():
    script = '''
    tell application "Notes"
        set output to ""
        repeat with n in notes
            set output to output & name of n & "\n"
        end repeat
        if output is "" then
            return "No notes found"
        else
            return output
        end if
    end tell
    '''
    return run_applescript(script)

def parse_note_from_message(user_message):
    prompt = f"""Extract note details from this message.

Message: "{user_message}"

Respond with ONLY a JSON object:
{{
    "action": "create" or "append" or "read" or "list",
    "title": "note title or null",
    "content": "note body content or null"
}}

Rules:
- action is what to do with the note
- title is the note name — infer it from context if not explicit
- content is the body to write (for create/append)
- If just "take a note: X", action is create, infer a short title from X
"""
    response = safe_groq_completion(
        model="llama-3.1-8b-instant",
        messages=[{"role": "user", "content": prompt}],
        max_tokens=150,
    )
    content = response.choices[0].message.content.strip()
    if "```" in content:
        content = content.split("```")[1]
        if content.startswith("json"):
            content = content[4:]
    return json.loads(content.strip().strip("`"))

def notes_action(user_message):
    msg = user_message.lower()

    note_keywords = ["note", "notes", "take a note", "jot", "write down", "save this"]
    if not any(kw in msg for kw in note_keywords):
        return None

    try:
        parsed = parse_note_from_message(user_message)
        action = parsed.get("action", "create")
        title = parsed.get("title")
        content = parsed.get("content", "")

        if action == "list":
            return list_notes()
        if action == "read" and title:
            return get_note(title)
        if action == "append" and title:
            return append_to_note(title, content or "")
        if action == "create" and title:
            return create_note(title, content or "")

        return None
    except Exception as e:
        print(f"[Notes error: {e}]")
        return None


# ─────────────────────────────────────────
# CONTACTS
# ─────────────────────────────────────────

def find_contact(name):
    safe_name = name.replace('"', '\\"')
    script = f'''
    tell application "Contacts"
        set matches to (people whose name contains "{safe_name}")
        if length of matches is 0 then
            return "Not found"
        end if
        set p to item 1 of matches
        set output to name of p & "\n"
        repeat with ph in phones of p
            set output to output & label of ph & ": " & value of ph & "\n"
        end repeat
        repeat with em in emails of p
            set output to output & "Email: " & value of em & "\n"
        end repeat
        return output
    end tell
    '''
    result = run_applescript(script)
    if result == "Not found":
        return f"No contact found for '{name}'."
    return result

def contacts_action(user_message):
    msg = user_message.lower()

    contact_keywords = ["contact", "phone number", "number for", "call", "text", "email for", "what's", "who is"]
    action_keywords = ["number", "phone", "email", "contact", "reach", "call", "find"]

    if not any(kw in msg for kw in contact_keywords):
        return None

    # Must have an action keyword too to avoid catching general "call X" differently
    if not any(kw in msg for kw in action_keywords):
        return None

    # Extract name — remove filler words
    name = msg
    for w in ["what's", "what is", "the", "phone", "number", "for", "contact",
              "email", "of", "can you", "find", "look up", "get me", "reach", "how do i"]:
        name = name.replace(w, "")
    name = name.strip().title()

    if not name or len(name) < 2:
        return None

    return find_contact(name)
