import os
import subprocess
import threading
import logging
from dataclasses import dataclass
from typing import Optional, Dict, Any

from capabilities.common import parse_llm_json, run_applescript, safe_groq_completion
from task_manager import TASK_MANAGER

logger = logging.getLogger("iris.messages")


def send_imessage(contact, message):
    safe_message = message.replace('"', '\\"')
    safe_contact = contact.replace('"', '\\"')

    phone_raw = _lookup_phone(contact)
    phone_digits = "".join(c for c in phone_raw if c.isdigit())

    if len(phone_digits) >= 10:
        phone = "+1" + phone_digits[-10:] if len(phone_digits) == 10 else "+" + phone_digits
        script = f'''
        tell application "Messages"
            try
                set targetService to 1st service whose service type = iMessage
                set targetBuddy to buddy "{phone}" of targetService
                send "{safe_message}" to targetBuddy
            on error
                set targetService to 1st service whose service type = SMS
                set targetBuddy to buddy "{phone}" of targetService
                send "{safe_message}" to targetBuddy
            end try
        end tell
        '''
    else:
        script = f'''
        tell application "Messages"
            try
                set targetService to 1st service whose service type = iMessage
                set targetBuddy to buddy "{safe_contact}" of targetService
                send "{safe_message}" to targetBuddy
            on error
                set targetService to 1st service whose service type = SMS
                set targetBuddy to buddy "{safe_contact}" of targetService
                send "{safe_message}" to targetBuddy
            end try
        end tell
        '''

    result = run_applescript(script)
    if result and "Error" in result:
        return f"Couldn't send the message, sir — {result}"
    return f"Message sent to {contact}."


CONTACT_ALIASES = {
    "bro": "Bro",
    "my brother": "Bro",
    "brother": "Bro",
    "samir": "Bro",
    "my mom": "Mom",
    "my mother": "Mom",
    "mom": "Mom",
    "mama": "Mom",
    "mommy": "Mom",
    "mother": "Mom",
    "eric luscia": "Eric Lusha",
    "eric lucia": "Eric Lusha",
    "eric lusia": "Eric Lusha",
    "dad": "Baba Toronto",
    "my dad": "Baba Toronto",
    "father": "Baba Toronto",
    "my father": "Baba Toronto",
    "baba": "Baba Toronto",
    "my baba": "Baba Toronto",
    "andriy": "Andriy K",
    "andrei": "Andriy K",
    "andrei k": "Andriy K",
    "andrew k": "Andriy K",
    "jozef": "Jozef Dedivanaj",
    "josef": "Jozef Dedivanaj",
    "joseph dedivanaj": "Jozef Dedivanaj",
    "pieter": "Pieter Veldhuijzen",
    "peter": "Pieter Veldhuijzen",
    "peter v": "Pieter Veldhuijzen",
    "krist": "Krist Veseli",
    "krist veseli": "Krist Veseli",
    "kris veseli": "Krist Veseli",
    "gianni": "Gianni Manzella",
    "johnny manzella": "Gianni Manzella",
    "johnny": "Gianni Manzella",
}


def _resolve_contact_alias(name):
    if not name:
        return name
    return CONTACT_ALIASES.get(name.lower().strip(), name)


def _ensure_contacts_running():
    import time as _time

    check = subprocess.run(
        [
            "osascript",
            "-e",
            'tell application "System Events" to return (name of every process) contains "Contacts"',
        ],
        capture_output=True,
        text=True,
        timeout=5,
    ).stdout.strip()
    if check != "true":
        subprocess.Popen(["open", "-a", "Contacts"])
        _time.sleep(2)


def _lookup_phone_to_name(last10_digits):
    script = f'''
    tell application "Contacts"
        set matchPeople to (every person whose phones contains (first phone whose value contains "{last10_digits}"))
        if length of matchPeople > 0 then
            return name of item 1 of matchPeople
        end if
        return ""
    end tell
    '''
    try:
        result = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=5)
        return result.stdout.strip() or None
    except Exception:
        return None


def _lookup_phone(contact_name):
    _ensure_contacts_running()
    safe = contact_name.replace('"', '\\"')
    script = f'''
    tell application "Contacts"
        set matchPeople to (every person whose name contains "{safe}")
        if length of matchPeople > 0 then
            set p to item 1 of matchPeople
            set phoneList to phones of p
            if (count of phoneList) > 0 then
                return value of item 1 of phoneList
            end if
        end if
        return ""
    end tell
    '''
    result = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=10)
    return result.stdout.strip()


def read_group_chat(chat_name, limit=30, date_filter="today"):
    import sqlite3 as _sqlite3
    import re as _re

    def _norm(s):
        return _re.sub(r"[^a-z0-9]", "", (s or "").lower())

    try:
        db = os.path.expanduser("~/Library/Messages/chat.db")
        conn = _sqlite3.connect(db)
        cur = conn.cursor()

        # First: exact substring LIKE match
        cur.execute(
            """
            SELECT c.ROWID, c.display_name, c.chat_identifier
            FROM chat c
            WHERE c.display_name LIKE ?
            LIMIT 1
        """,
            (f"%{chat_name}%",),
        )
        chat_row = cur.fetchone()

        # Second: normalized alphanumeric match (handles "Freak S.U." → "FreakSU")
        if not chat_row:
            chat_norm = _norm(chat_name)
            if chat_norm:
                cur.execute(
                    "SELECT ROWID, display_name, chat_identifier FROM chat WHERE display_name IS NOT NULL AND display_name != ''"
                )
                all_chats = cur.fetchall()
                for row in all_chats:
                    if _norm(row[1]) == chat_norm:
                        chat_row = row
                        break
                # Third: partial word overlap (e.g. "freaksu" contains "freak")
                if not chat_row and len(chat_norm) >= 4:
                    best, best_score = None, 0
                    for row in all_chats:
                        dn = _norm(row[1])
                        if not dn:
                            continue
                        overlap = len(set(chat_norm) & set(dn))
                        shorter = min(len(chat_norm), len(dn))
                        score = overlap / shorter if shorter else 0
                        if score > 0.8 and score > best_score:
                            best, best_score = row, score
                    chat_row = best

        if not chat_row:
            conn.close()
            return f"No group chat named '{chat_name}' found."

        chat_id, display_name, chat_identifier = chat_row

        if date_filter == "yesterday":
            date_clause = 'date(datetime(m.date/1000000000 + 978307200, "unixepoch", "localtime")) = date("now", "localtime", "-1 day")'
        elif date_filter == "week":
            date_clause = 'date(datetime(m.date/1000000000 + 978307200, "unixepoch", "localtime")) >= date("now", "localtime", "-7 days")'
        else:
            date_clause = 'date(datetime(m.date/1000000000 + 978307200, "unixepoch", "localtime")) = date("now", "localtime")'

        def _fetch_rows(clause):
            cur.execute(
                f"""
                SELECT m.text, h.id, m.is_from_me,
                       datetime(m.date/1000000000 + 978307200, "unixepoch", "localtime") as sent_at
                FROM message m
                JOIN chat_message_join cmj ON m.ROWID = cmj.message_id
                LEFT JOIN handle h ON m.handle_id = h.ROWID
                WHERE cmj.chat_id = ?
                AND m.text IS NOT NULL AND m.text != ""
                AND {clause}
                ORDER BY m.date DESC
                LIMIT ?
            """,
                (chat_id, limit),
            )
            return cur.fetchall()

        rows = _fetch_rows(date_clause)
        period = {"yesterday": "yesterday", "week": "this week"}.get(date_filter, "today")

        if not rows and date_filter == "today":
            week_clause = 'date(datetime(m.date/1000000000 + 978307200, "unixepoch", "localtime")) >= date("now", "localtime", "-7 days")'
            rows = _fetch_rows(week_clause)
            period = "recently"

        conn.close()

        if not rows:
            return f"No messages found in {display_name or chat_name} {period}."

        _ensure_contacts_running()

        _contact_cache = {}

        def _resolve_sender(handle):
            if not handle:
                return "Unknown"
            digits = "".join(c for c in handle if c.isdigit())
            last10 = digits[-10:] if len(digits) >= 10 else digits
            if not last10:
                return handle
            if last10 in _contact_cache:
                return _contact_cache[last10]
            name = _lookup_phone_to_name(last10)
            _contact_cache[last10] = name or handle
            return _contact_cache[last10]

        lines = []
        for text, handle, is_from_me, sent_at in reversed(rows):
            time_str = sent_at.split(" ")[1][:5] if sent_at else "?"
            sender = "You" if is_from_me else _resolve_sender(handle)
            lines.append(f"[{time_str}] {sender}: {text}")

        transcript = "\n".join(lines)
        return f"GROUP CHAT '{display_name or chat_name}' ({period.upper()}):\n{transcript}"

    except Exception as e:
        print(f"[Group chat error: {e}]")
        return None


def _fmt_msg_time(ts):
    from datetime import datetime as _dt

    try:
        d = _dt.strptime(ts, "%Y-%m-%d %H:%M:%S")
        return d.strftime("%B %-d at %-I:%M %p")
    except Exception:
        return ts


def _get_dm_chat_ids(last10):
    import sqlite3 as _sqlite3

    db = os.path.expanduser("~/Library/Messages/chat.db")
    conn = _sqlite3.connect(db)
    cur = conn.cursor()
    cur.execute(
        """
        SELECT c.ROWID
        FROM chat c
        JOIN chat_handle_join chj ON c.ROWID = chj.chat_id
        JOIN handle h ON chj.handle_id = h.ROWID
        WHERE h.id LIKE ?
        AND (SELECT COUNT(*) FROM chat_handle_join WHERE chat_id = c.ROWID) = 1
        ORDER BY c.ROWID DESC
    """,
        (f"%{last10}%",),
    )
    rows = cur.fetchall()
    conn.close()
    return [r[0] for r in rows]


def read_last_message(contact, sent_by_me=False):
    import sqlite3 as _sqlite3

    phone_raw = _lookup_phone(contact)
    phone_digits = "".join(c for c in phone_raw if c.isdigit())
    last10 = phone_digits[-10:] if len(phone_digits) >= 10 else ""

    if not last10:
        return f"Couldn't find {contact} in Contacts."

    try:
        chat_ids = _get_dm_chat_ids(last10)
        if not chat_ids:
            return f"No messages found from {contact}."

        db = os.path.expanduser("~/Library/Messages/chat.db")
        conn = _sqlite3.connect(db)
        cur = conn.cursor()
        placeholders = ",".join("?" * len(chat_ids))
        is_from_me_val = 1 if sent_by_me else 0

        cur.execute(
            f"""
            SELECT m.text, datetime(m.date/1000000000 + 978307200, "unixepoch", "localtime")
            FROM message m
            JOIN chat_message_join cmj ON m.ROWID = cmj.message_id
            WHERE cmj.chat_id IN ({placeholders})
            AND m.text IS NOT NULL AND m.text != ""
            AND m.is_from_me = ?
            ORDER BY m.date DESC
            LIMIT 1
        """,
            chat_ids + [is_from_me_val],
        )
        row = cur.fetchone()
        conn.close()

        if row:
            text, ts = row
            if sent_by_me:
                return f"Last thing you texted {contact}: \"{text}\" — {_fmt_msg_time(ts)}"
            return f"Last message from {contact}: \"{text}\" — {_fmt_msg_time(ts)}"

        return f"No {'sent ' if sent_by_me else ''}messages found {'to' if sent_by_me else 'from'} {contact}."
    except Exception as e:
        print(f"[Messages DB error: {e}]")
        return None


def read_dm_summary(contact, limit=25):
    import sqlite3 as _sqlite3

    phone_raw = _lookup_phone(contact)
    phone_digits = "".join(c for c in phone_raw if c.isdigit())
    last10 = phone_digits[-10:] if len(phone_digits) >= 10 else ""

    if not last10:
        return f"Couldn't find {contact} in Contacts."

    try:
        chat_ids = _get_dm_chat_ids(last10)
        if not chat_ids:
            return f"No messages found with {contact}."

        db = os.path.expanduser("~/Library/Messages/chat.db")
        conn = _sqlite3.connect(db)
        cur = conn.cursor()
        placeholders = ",".join("?" * len(chat_ids))

        cur.execute(
            f"""
            SELECT m.text, datetime(m.date/1000000000 + 978307200, "unixepoch", "localtime"), m.is_from_me
            FROM message m
            JOIN chat_message_join cmj ON m.ROWID = cmj.message_id
            WHERE cmj.chat_id IN ({placeholders})
            AND m.text IS NOT NULL AND m.text != ""
            ORDER BY m.date DESC
            LIMIT ?
        """,
            chat_ids + [limit],
        )
        rows = cur.fetchall()
        conn.close()

        if not rows:
            return f"No messages found with {contact}."

        lines = []
        for text, ts, is_from_me in reversed(rows):
            time_str = ts.split(" ")[1][:5] if ts else "?"
            sender = "You" if is_from_me else contact
            lines.append(f"[{time_str}] {sender}: {text}")

        transcript = "\n".join(lines)

        try:
            summary_response = safe_groq_completion(
                model="llama-3.1-8b-instant",
                messages=[
                    {
                        "role": "user",
                        "content": (
                            f"Summarize this conversation between Saif and {contact} in 2-4 natural spoken sentences. "
                            "Focus on what they were actually talking about — topics, decisions, anything notable. "
                            "No bullet points, no headers.\n\n"
                            f"{transcript}"
                        ),
                    }
                ],
                max_tokens=200,
            )
            return summary_response.choices[0].message.content.strip()
        except Exception:
            return f"DM '{contact}' (RECENT):\n{transcript}"

    except Exception as e:
        logger.warning("DM summary error: %s", e)
        return None


def classify_message_intent(user_message):
    import re as _re

    user_message = _re.sub(r"(\w),\s+(\w)", r"\1 \2", user_message)
    chats = _get_all_group_chats()
    chat_names = ", ".join(f'"{n}"' for _, n in chats[:30] if n)

    prompt = f"""You are parsing a voice command for an iMessage assistant. Classify what the user wants.

User said: "{user_message}"

Known group chats: {chat_names}

Respond with ONLY a JSON object:
{{
    "action": "send" | "read_dm" | "summarize_dm" | "read_group" | "quick_reply" | "none",
    "contact": "person name for DM, or null",
    "chat_name": "group chat name from the known list, or null",
    "message_text": "text to send if action=send or quick_reply, or null",
    "period": "today" | "yesterday" | "week",
    "sent_by_me": true | false
}}

CRITICAL DISTINCTION — read carefully:
- action "send": user names a contact to send TO ("text bro saying X", "hit mom up saying X", "send Eric a message")
- action "quick_reply": user says "reply" or "respond" with NO specific contact named, OR says "reply to [last person]" — these are replies to whoever just texted.
- action "read_dm": read the LAST single message from/to a person ("what did X say", "last text from X")
- action "summarize_dm": summary/catchup of conversation ("catch me up on my chat with X", "summarize my convo with X")
- action "read_group": read a group chat ("what's going on in X", "what were they saying in X")
- action "none": not a message command
- For chat_name: use EXACT name from known list. "bro", "mom", "dad" are contacts NOT group chats
- period: "today" default, "yesterday"/"week" if specified
- contact: first name fine ("mom", "bro"). For send: the target.
- sent_by_me: true ONLY if asking what THEY sent ("last thing I texted X")
"""
    try:
        response = safe_groq_completion(
            model="llama-3.1-8b-instant",
            messages=[{"role": "user", "content": prompt}],
            max_tokens=150,
        )
        return parse_llm_json(response.choices[0].message.content)
    except Exception as e:
        logger.warning("Intent classifier error: %s", e)
        return {"action": "none"}


def _get_all_group_chats():
    import sqlite3 as _sqlite3

    try:
        db = os.path.expanduser("~/Library/Messages/chat.db")
        conn = _sqlite3.connect(db)
        cur = conn.cursor()
        cur.execute(
            "SELECT ROWID, display_name FROM chat WHERE display_name IS NOT NULL AND display_name != '' AND display_name NOT LIKE 'urn:%'"
        )
        chats = cur.fetchall()
        conn.close()
        return chats
    except Exception:
        return []


_WHISPER_CORRECTIONS = {
    "role role": "roll roll",
    "wall roll": "roll roll",
    "roll role": "roll roll",
    "demand": "mandem",
    "mandam": "mandem",
    "mandim": "mandem",
    "mandom": "mandem",
    "mandum": "mandem",
    "free guess you": "freaksu",
    "free gas you": "freaksu",
    "freak s u": "freaksu",
    "freak s.u.": "freaksu",
    "freak s you": "freaksu",
    "freak sue": "freaksu",
    "freaks you": "freaksu",
    "freak you": "freaksu",
    "gym bro": "gym bros",
    "real niggas": "real niggas inc",
    "the lines": "the lions",
    "the line": "the lion",
    "detroit lines": "detroit lions",
    "detroit line": "detroit lions",
}


def _normalize_for_chat_match(text):
    t = text.lower()
    for wrong, right in _WHISPER_CORRECTIONS.items():
        t = t.replace(wrong, right)
    return t


def _match_group_chat_name(user_message):
    msg_lower = _normalize_for_chat_match(user_message)
    chats = _get_all_group_chats()
    if not chats:
        return None

    import re as _re

    msg_norm = _re.sub(r"[^a-z0-9]", "", msg_lower)
    msg_words = set(_re.findall(r"\b[a-z0-9]+\b", msg_lower))

    best_name = None
    best_score = 0

    for _, name in chats:
        name_lower = name.lower().strip()
        if not name_lower:
            continue
        name_norm = _re.sub(r"[^a-z0-9]", "", name_lower)

        if name_lower in msg_lower:
            score = len(name_lower) * 10
        elif name_norm and len(name_norm) >= 4 and name_norm in msg_norm:
            score = len(name_norm) * 8
        else:
            name_words = [w for w in _re.findall(r"\b[a-z0-9]+\b", name_lower) if len(w) > 2]
            matches = sum(1 for w in name_words if w in msg_words)
            rare_matches = sum(
                1
                for w in name_words
                if w in msg_words
                and len(w) > 4
                and w
                not in {
                    "about",
                    "today",
                    "talking",
                    "their",
                    "these",
                    "there",
                    "going",
                    "with",
                    "what",
                    "that",
                    "this",
                    "from",
                    "they",
                    "were",
                    "have",
                    "been",
                }
            )
            if rare_matches >= 1:
                score = rare_matches * 12
            elif len(name_words) == 1:
                score = matches * 10
            else:
                score = matches * 5

        if score > best_score:
            best_score = score
            best_name = name

    return best_name if best_score >= 10 else None


IMESSAGE_KEYWORDS = [
    "text",
    "imessage",
    "message",
    "send a message",
    "tell",
    "read my message",
    "last message",
    "reply to",
    "respond to",
    "what did",
    "did they text",
    "check my messages",
    "group chat",
    "group text",
    "breakdown",
    "what were they talking",
    "what was",
    "talking about",
    "said in",
    "what's",
    "whats",
    "update",
    "saying",
    "sent",
    "hit",
    "shoot",
    "catch me up",
    "going on",
    "been saying",
    "last thing",
    "send bro",
    "send mom",
    "send dad",
    "send sis",
    "send him",
    "send her",
    "send them",
    "send something",
    "send a",
    "send an",
]


SMART_REPLY_VIP = {"Mom", "Bro", "Baba Toronto"}


@dataclass
class _SmartReplyState:
    last_incoming: Optional[Dict[str, Any]] = None
    monitor_last_ts: Optional[str] = None


_smart_reply_state = _SmartReplyState()


def _is_urgent(text, sender):
    _urgent_kw = [
        "urgent",
        "asap",
        "emergency",
        "right now",
        "call me",
        "hurry",
        "where are you",
        "where r u",
        "waiting for you",
        "help me",
        "please help",
    ]
    if any(kw in text.lower() for kw in _urgent_kw):
        return True

    try:
        res = safe_groq_completion(
            model="llama-3.1-8b-instant",
            messages=[
                {
                    "role": "user",
                    "content": (
                        "Is this text message genuinely urgent? "
                        "Urgent = emergency, all-caps URGENT/NOW/ASAP, clear distress, "
                        "asking WHERE someone is (implying they're waiting), needs immediate response.\n"
                        "NOT urgent: casual questions, small talk, 'are you free?', normal requests.\n\n"
                        f"From: {sender}\nMessage: \"{text}\"\n\nAnswer only: yes or no."
                    ),
                }
            ],
            max_tokens=5,
            temperature=0,
        )
        return "yes" in res.choices[0].message.content.lower()
    except Exception:
        return False


def _compose_smart_reply(incoming_text, sender):
    tone = (
        "respectful and warm, like texting your parent — keep it brief"
        if sender in {"Mom", "Baba Toronto"}
        else "casual and natural, like texting a friend — short, no fluff"
    )
    try:
        res = safe_groq_completion(
            model="llama-3.1-8b-instant",
            messages=[
                {
                    "role": "user",
                    "content": (
                        "You are Saif, a 20yo college student. Write ONE short reply to this message. "
                        f"Tone: {tone}. Max 10 words. No quotes, no explanation.\n\n"
                        f"From {sender}: \"{incoming_text}\"\n\nReply:"
                    ),
                }
            ],
            max_tokens=30,
            temperature=0.8,
        )
        return res.choices[0].message.content.strip().strip('"').strip("'")
    except Exception:
        return "Sounds good."


def _get_latest_incoming_ts():
    import sqlite3 as _sq

    try:
        db = os.path.expanduser("~/Library/Messages/chat.db")
        conn = _sq.connect(db)
        cur = conn.cursor()
        cur.execute(
            """
            SELECT MAX(datetime(m.date/1000000000 + 978307200, "unixepoch", "localtime"))
            FROM message m WHERE m.is_from_me = 0 AND m.text IS NOT NULL AND m.text != ""
        """
        )
        row = cur.fetchone()
        conn.close()
        return row[0] if row and row[0] else "2000-01-01 00:00:00"
    except Exception:
        return "2000-01-01 00:00:00"


def _poll_new_messages():
    import sqlite3 as _sq

    if _smart_reply_state.monitor_last_ts is None:
        _smart_reply_state.monitor_last_ts = _get_latest_incoming_ts()
        return []
    try:
        db = os.path.expanduser("~/Library/Messages/chat.db")
        conn = _sq.connect(db)
        cur = conn.cursor()
        cur.execute(
            """
            SELECT m.text, h.id, datetime(m.date/1000000000 + 978307200, "unixepoch", "localtime")
            FROM message m
            JOIN handle h ON m.handle_id = h.ROWID
            WHERE m.is_from_me = 0
            AND m.text IS NOT NULL AND m.text != ""
            AND datetime(m.date/1000000000 + 978307200, "unixepoch", "localtime") > ?
            ORDER BY m.date ASC
        """,
            (_smart_reply_state.monitor_last_ts,),
        )
        rows = cur.fetchall()
        conn.close()
        if rows:
            _smart_reply_state.monitor_last_ts = rows[-1][2]
        return rows
    except Exception as e:
        print(f"[Smart reply poll error: {e}]")
        return []


def _handle_incoming(text, handle):
    from voice import speak_text

    try:
        digits = "".join(c for c in handle if c.isdigit())
        last10 = digits[-10:] if len(digits) >= 10 else digits
        name = (_lookup_phone_to_name(last10) if last10 else None) or handle

        is_vip = name in SMART_REPLY_VIP
        if not is_vip and not _is_urgent(text, name):
            return

        _smart_reply_state.last_incoming = {"name": name, "text": text}

        suggested = _compose_smart_reply(text, name)

        speak_text(
            f"Sir, {name} texted you: \"{text}\". "
            f"Would you like me to reply with: \"{suggested}\"?"
        )
    except Exception as e:
        logger.warning("Smart reply handler error: %s", e)


def _smart_reply_loop(stop_event):
    _poll_new_messages()
    while not stop_event.is_set():
        stop_event.wait(20)
        if stop_event.is_set():
            break
        try:
            new_msgs = _poll_new_messages()
            for text, handle, _ in new_msgs:
                threading.Thread(target=_handle_incoming, args=(text, handle), daemon=True).start()
        except Exception as e:
            logger.warning("Smart reply loop error: %s", e)


def start_smart_reply_monitor():
    started = TASK_MANAGER.start_loop("smart_reply", _smart_reply_loop)
    if started:
        logger.info("Smart reply monitor started")


def send_quick_reply(reply_text, contact=None):
    target = contact
    if not target and _smart_reply_state.last_incoming:
        target = _smart_reply_state.last_incoming["name"]
    if not target:
        return "Not sure who to reply to, sir — who should I send it to?"
    return send_imessage(target, reply_text)


def _compose_message_if_needed(user_request, message_text):
    description_signals = [
        "a sincere",
        "an apology",
        "a funny",
        "a short",
        "a quick",
        "a message",
        "something",
        "a text",
        "a nice",
        "a formal",
        "an excuse",
        "a reason",
        "congratulating",
        "thanking",
        "apologizing",
    ]
    msg_lower = message_text.lower().strip()
    is_description = any(msg_lower.startswith(s) for s in description_signals) or any(
        s in msg_lower for s in ["apology", "excuse", "congratul", "thank", "sorry for"]
    )

    if not is_description:
        return message_text

    try:
        prompt = f"""The user asked Iris to send this type of message: "{user_request}"
The message to compose is described as: "{message_text}"

Write ONLY the actual message text to send — no quotes, no explanation, no prefix.
Keep it natural, casual, and genuine. 1-3 sentences max."""
        response = safe_groq_completion(
            model="llama-3.1-8b-instant",
            messages=[{"role": "user", "content": prompt}],
            max_tokens=100,
        )
        composed = response.choices[0].message.content.strip().strip('"').strip("'")
        logger.info("Composed message: %s", composed)
        return composed
    except Exception as e:
        logger.warning("Message compose error: %s", e)
        return message_text


def imessage_action(user_message):
    msg = user_message.lower()

    if any(w in msg for w in ["calendar", "reminder", "remind me", "schedule", "appointment"]):
        return None

    if not any(kw in msg for kw in IMESSAGE_KEYWORDS):
        return None

    try:
        intent = classify_message_intent(user_message)
        action = intent.get("action", "none")
        logger.info("iMessage intent: %s", intent)

        if action == "none":
            return None

        if action == "send":
            contact = _resolve_contact_alias(intent.get("contact"))
            message_text = intent.get("message_text")
            if contact and message_text:
                message_text = _compose_message_if_needed(user_message, message_text)
                return send_imessage(contact, message_text)

        if action == "read_dm":
            contact = _resolve_contact_alias(intent.get("contact"))
            sent_by_me = intent.get("sent_by_me", False)
            if contact:
                result = read_last_message(contact.title(), sent_by_me=sent_by_me)
                if not result or "No messages found" in result or "No sent messages" in result:
                    result = read_last_message(contact, sent_by_me=sent_by_me)
                return result

        if action == "quick_reply":
            raw_contact = intent.get("contact")
            contact = _resolve_contact_alias(raw_contact) if raw_contact else None
            message_text = intent.get("message_text")
            if message_text:
                message_text = _compose_message_if_needed(user_message, message_text)
                return send_quick_reply(message_text, contact)
            return None

        if action == "summarize_dm":
            contact = _resolve_contact_alias(intent.get("contact"))
            if contact:
                result = read_dm_summary(contact.title())
                if not result or "No messages found" in result:
                    result = read_dm_summary(contact)
                return result

        if action == "read_group":
            chat_name = intent.get("chat_name")
            if not chat_name:
                chat_name = _match_group_chat_name(user_message)
            if chat_name:
                print(f"[Iris reading group chat: {chat_name}]")
                period = intent.get("period", "today")
                return read_group_chat(chat_name, date_filter=period)

        return None
    except Exception as e:
        print(f"[iMessage error: {e}]")
        return None
