"""
Messages / Mail adapter — AppleScript control for Messages and Mail.

Uses AppleScript for thread selection, conversation reading, and composing.
"""

import subprocess
import logging
from typing import List, Optional

logger = logging.getLogger("iris.apps.messages")


def _apple_str(value: str) -> str:
    return (value or "").replace("\\", "\\\\").replace('"', '\\"')


def _as(script: str, timeout: int = 10) -> str:
    try:
        r = subprocess.run(["osascript", "-e", script],
                           capture_output=True, text=True, timeout=timeout)
        return r.stdout.strip() if r.returncode == 0 else f"error: {r.stderr.strip()}"
    except Exception as exc:
        return f"error: {exc}"


class MessagesAdapter:
    """Adapter for Messages and Mail."""

    def __init__(self, app_name: str = "Messages"):
        self.app = app_name if "mail" in app_name.lower() else "Messages"

    # ── Messages ──────────────────────────────────────────────────────────────

    def send_message(self, to: str, body: str) -> str:
        """Send an iMessage or SMS to a contact."""
        safe_to = _apple_str(to)
        safe_body = _apple_str(body)
        script = f'''
tell application "Messages"
    set targetService to 1st account whose service type = iMessage
    set targetBuddy to participant "{safe_to}" of targetService
    send "{safe_body}" to targetBuddy
end tell'''
        result = _as(script)
        if "error" in result:
            return f"Could not send message to '{to}': {result}"
        return f"Sent message to '{to}'."

    def open_conversation(self, contact: str) -> str:
        """Open a Messages conversation with a contact."""
        safe_contact = _apple_str(contact)
        script = f'''
tell application "Messages"
    activate
end tell
tell application "System Events"
    tell process "Messages"
        keystroke "n" using command down
        delay 0.4
        keystroke "{safe_contact}"
        delay 0.5
        key code 36
    end tell
end tell'''
        _as(script)
        return f"Opened conversation with '{contact}'."

    def get_recent_messages(self, contact: str, count: int = 5) -> str:
        """Read the last N messages from a conversation via AppleScript."""
        safe_contact = _apple_str(contact)
        script = f'''
tell application "Messages"
    set theChat to first chat whose name contains "{safe_contact}"
    set msgs to messages of theChat
    set total to count of msgs
    set startIdx to total - {count - 1}
    if startIdx < 1 then set startIdx to 1
    set output to ""
    repeat with i from startIdx to total
        set m to item i of msgs
        set output to output & (sender of m) & ": " & content of m & linefeed
    end repeat
    return output
end tell'''
        result = _as(script)
        if "error" in result:
            return f"Could not read messages from '{contact}': {result}"
        return result or "No messages found."

    # ── Mail ─────────────────────────────────────────────────────────────────

    def compose_mail(self, to: str, subject: str, body: str) -> str:
        """Open a new Mail compose window with prefilled fields."""
        safe_to = _apple_str(to)
        safe_subject = _apple_str(subject)
        safe_body = _apple_str(body).replace("\n", "\\n")
        script = f'''
tell application "Mail"
    activate
    set newMsg to make new outgoing message with properties {{
        subject: "{safe_subject}",
        content: "{safe_body}",
        visible: true
    }}
    tell newMsg
        make new to recipient with properties {{address: "{safe_to}"}}
    end tell
end tell'''
        result = _as(script)
        if "error" in result:
            return f"Could not compose email to '{to}': {result}"
        return f"Composed email to '{to}' with subject '{subject}'."

    def send_mail(self, to: str, subject: str, body: str) -> str:
        """Compose and immediately send an email."""
        safe_to = _apple_str(to)
        safe_subject = _apple_str(subject)
        safe_body = _apple_str(body).replace("\n", "\\n")
        script = f'''
tell application "Mail"
    activate
    set newMsg to make new outgoing message with properties {{
        subject: "{safe_subject}",
        content: "{safe_body}",
        visible: false
    }}
    tell newMsg
        make new to recipient with properties {{address: "{safe_to}"}}
    end tell
    send newMsg
end tell'''
        result = _as(script)
        if "error" in result:
            return f"Could not send email to '{to}': {result}"
        return f"Sent email to '{to}'."

    def get_inbox_subjects(self, count: int = 5) -> str:
        """Return the subjects of the most recent inbox messages."""
        script = f'''
tell application "Mail"
    set inboxMsgs to messages of inbox
    set total to count of inboxMsgs
    set startIdx to total - {count - 1}
    if startIdx < 1 then set startIdx to 1
    set output to ""
    repeat with i from startIdx to total
        set m to item i of inboxMsgs
        set output to output & (sender of m) & " — " & (subject of m) & linefeed
    end repeat
    return output
end tell'''
        result = _as(script)
        if "error" in result:
            return f"Could not read inbox: {result}"
        return result or "Inbox is empty."

    def open_mail_message(self, subject_fragment: str) -> str:
        """Open the first mail message whose subject contains the given text."""
        safe_subject_fragment = _apple_str(subject_fragment)
        script = f'''
tell application "Mail"
    activate
    set theMsg to first message of inbox whose subject contains "{safe_subject_fragment}"
    open theMsg
    return "opened"
end tell'''
        result = _as(script)
        if result == "opened":
            return f"Opened email with subject containing '{subject_fragment}'."
        return f"Could not find email with subject containing '{subject_fragment}'."

    # ── Unified runner ────────────────────────────────────────────────────────

    def run(self, action: str, **kwargs) -> str:
        dispatch = {
            "send_message": self.send_message,
            "open_conversation": self.open_conversation,
            "get_recent_messages": self.get_recent_messages,
            "compose_mail": self.compose_mail,
            "send_mail": self.send_mail,
            "get_inbox_subjects": self.get_inbox_subjects,
            "open_mail_message": self.open_mail_message,
        }
        fn = dispatch.get(action)
        if not fn:
            return f"MessagesAdapter: unknown action '{action}'"
        try:
            return str(fn(**kwargs))
        except Exception as exc:
            return f"MessagesAdapter.{action} error: {exc}"
