"""
Google integration — Gmail and Drive via Google APIs.
Requires GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in .env.
Activate with: "Hey Iris, connect my Google account"
"""

import base64
import json
import requests
from email.mime.text import MIMEText
from oauth_manager import google_headers, is_connected

GMAIL_BASE = "https://gmail.googleapis.com/gmail/v1/users/me"
DRIVE_BASE = "https://www.googleapis.com/drive/v3"

# ─────────────────────────────────────────
# GMAIL
# ─────────────────────────────────────────

def gmail_list_unread(limit=5):
    headers = google_headers()
    if not headers:
        return "Google account not connected, sir."

    resp = requests.get(
        f"{GMAIL_BASE}/messages",
        headers=headers,
        params={"q": "is:unread in:inbox", "maxResults": limit}
    )
    data = resp.json()
    messages = data.get("messages", [])
    if not messages:
        return "No unread emails, sir."

    results = []
    for m in messages[:limit]:
        detail = requests.get(f"{GMAIL_BASE}/messages/{m['id']}", headers=headers,
                              params={"format": "metadata",
                                      "metadataHeaders": ["From", "Subject"]}).json()
        headers_list = detail.get("payload", {}).get("headers", [])
        sender  = next((h["value"] for h in headers_list if h["name"] == "From"), "Unknown")
        subject = next((h["value"] for h in headers_list if h["name"] == "Subject"), "(no subject)")
        results.append(f"From {sender}: {subject}")

    return "\n".join(results)

def gmail_read_from(contact, limit=1):
    headers = google_headers()
    if not headers:
        return "Google account not connected, sir."

    resp = requests.get(
        f"{GMAIL_BASE}/messages",
        headers=headers,
        params={"q": f"from:{contact}", "maxResults": limit}
    )
    messages = resp.json().get("messages", [])
    if not messages:
        return f"No emails found from {contact}."

    detail = requests.get(
        f"{GMAIL_BASE}/messages/{messages[0]['id']}",
        headers=headers,
        params={"format": "full"}
    ).json()

    payload = detail.get("payload", {})
    headers_list = payload.get("headers", [])
    sender  = next((h["value"] for h in headers_list if h["name"] == "From"), "Unknown")
    subject = next((h["value"] for h in headers_list if h["name"] == "Subject"), "(no subject)")

    # Extract body
    body = ""
    parts = payload.get("parts", [payload])
    for part in parts:
        if part.get("mimeType") == "text/plain":
            data = part.get("body", {}).get("data", "")
            if data:
                body = base64.urlsafe_b64decode(data + "==").decode("utf-8", errors="ignore")
                break

    body = body[:800] if len(body) > 800 else body
    return f"From {sender}\nSubject: {subject}\n\n{body}"

def gmail_send(to, subject, body):
    headers = google_headers()
    if not headers:
        return "Google account not connected, sir."

    message = MIMEText(body)
    message["to"]      = to
    message["subject"] = subject
    raw = base64.urlsafe_b64encode(message.as_bytes()).decode("utf-8")

    resp = requests.post(
        f"{GMAIL_BASE}/messages/send",
        headers={**headers, "Content-Type": "application/json"},
        json={"raw": raw}
    )
    if resp.status_code == 200:
        return f"Email sent to {to}."
    return f"Failed to send email: {resp.text}"

def gmail_search(query, limit=5):
    headers = google_headers()
    if not headers:
        return "Google account not connected, sir."

    resp = requests.get(
        f"{GMAIL_BASE}/messages",
        headers=headers,
        params={"q": query, "maxResults": limit}
    )
    messages = resp.json().get("messages", [])
    if not messages:
        return f"No emails found for '{query}'."

    results = []
    for m in messages[:limit]:
        detail = requests.get(
            f"{GMAIL_BASE}/messages/{m['id']}", headers=headers,
            params={"format": "metadata",
                    "metadataHeaders": ["From", "Subject", "Date"]}
        ).json()
        hl = detail.get("payload", {}).get("headers", [])
        sender  = next((h["value"] for h in hl if h["name"] == "From"), "Unknown")
        subject = next((h["value"] for h in hl if h["name"] == "Subject"), "(no subject)")
        results.append(f"{sender}: {subject}")

    return "\n".join(results)

def gmail_mark_read(message_id):
    headers = google_headers()
    if not headers:
        return False
    requests.post(
        f"{GMAIL_BASE}/messages/{message_id}/modify",
        headers={**headers, "Content-Type": "application/json"},
        json={"removeLabelIds": ["UNREAD"]}
    )
    return True


# ─────────────────────────────────────────
# GOOGLE DRIVE
# ─────────────────────────────────────────

def drive_list_recent(limit=10):
    headers = google_headers()
    if not headers:
        return "Google account not connected, sir."

    resp = requests.get(
        f"{DRIVE_BASE}/files",
        headers=headers,
        params={
            "pageSize": limit,
            "orderBy": "modifiedTime desc",
            "fields": "files(id,name,mimeType,modifiedTime)"
        }
    )
    files = resp.json().get("files", [])
    if not files:
        return "No files found in Drive."

    return "\n".join([f"{f['name']} ({f['mimeType'].split('.')[-1]})" for f in files])

def drive_find(name):
    headers = google_headers()
    if not headers:
        return "Google account not connected, sir."

    resp = requests.get(
        f"{DRIVE_BASE}/files",
        headers=headers,
        params={
            "q": f"name contains '{name}'",
            "fields": "files(id,name,webViewLink,modifiedTime)"
        }
    )
    files = resp.json().get("files", [])
    if not files:
        return f"No file found named '{name}' in Drive."

    f = files[0]
    return f"Found: {f['name']} — {f.get('webViewLink', 'no link')}"


# ─────────────────────────────────────────
# PARSE AND ROUTE
# ─────────────────────────────────────────

from dotenv import load_dotenv
from capabilities.common import safe_groq_completion

load_dotenv()

def _parse_gmail_command(user_message):
    prompt = f"""Parse this Gmail/Google Drive command.

Message: "{user_message}"

Respond with ONLY a JSON object:
{{
    "action": "list_unread" | "read_from" | "send" | "search" | "drive_recent" | "drive_find",
    "contact": "email or name or null",
    "subject": "email subject or null",
    "body": "email body or null",
    "query": "search query or filename or null"
}}
"""
    resp = safe_groq_completion(
        model="llama-3.1-8b-instant",
        messages=[{"role": "user", "content": prompt}],
        max_tokens=150,
    )
    content = resp.choices[0].message.content.strip()
    if "```" in content:
        content = content.split("```")[1]
        if content.startswith("json"):
            content = content[4:]
    return json.loads(content.strip().strip("`"))

GMAIL_KEYWORDS = [
    "gmail", "google mail", "google email",
    "send an email", "send email",
    "check gmail", "read gmail",
    "google drive", "drive", "my drive",
]

def google_action(user_message):
    msg = user_message.lower()
    if not any(kw in msg for kw in GMAIL_KEYWORDS):
        return None
    if not is_connected("google"):
        from oauth_manager import google_auth
        auth_result = google_auth()
        if "connected" not in auth_result.lower():
            return auth_result  # auth failed or timed out

    try:
        parsed = _parse_gmail_command(user_message)
        action = parsed.get("action")

        if action == "list_unread":
            return gmail_list_unread()
        elif action == "read_from" and parsed.get("contact"):
            return gmail_read_from(parsed["contact"])
        elif action == "send":
            if parsed.get("contact") and parsed.get("body"):
                return gmail_send(
                    parsed["contact"],
                    parsed.get("subject", "From Iris"),
                    parsed["body"]
                )
        elif action == "search" and parsed.get("query"):
            return gmail_search(parsed["query"])
        elif action == "drive_recent":
            return drive_list_recent()
        elif action == "drive_find" and parsed.get("query"):
            return drive_find(parsed["query"])

        return None
    except Exception as e:
        print(f"[Google action error: {e}]")
        return None
