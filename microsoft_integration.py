"""
Microsoft integration — Outlook email and OneDrive via Microsoft Graph API.
Requires MICROSOFT_CLIENT_ID and MICROSOFT_CLIENT_SECRET in .env.
Activate with: "Hey Iris, connect my Microsoft account"
"""

import json
import requests
import os
from dotenv import load_dotenv
from oauth_manager import microsoft_headers, is_connected
from capabilities.common import safe_groq_completion

load_dotenv()

GRAPH_BASE = "https://graph.microsoft.com/v1.0"

# ─────────────────────────────────────────
# OUTLOOK EMAIL
# ─────────────────────────────────────────

def outlook_list_unread(limit=5):
    headers = microsoft_headers()
    if not headers:
        return "Microsoft account not connected, sir."

    resp = requests.get(
        f"{GRAPH_BASE}/me/mailFolders/inbox/messages",
        headers=headers,
        params={
            "$filter": "isRead eq false",
            "$top": limit,
            "$select": "from,subject,receivedDateTime"
        }
    )
    messages = resp.json().get("value", [])
    if not messages:
        return "No unread emails in Outlook, sir."

    results = []
    for m in messages:
        sender  = m.get("from", {}).get("emailAddress", {}).get("name", "Unknown")
        subject = m.get("subject", "(no subject)")
        results.append(f"From {sender}: {subject}")

    return "\n".join(results)

def outlook_read_from(contact, limit=1):
    headers = microsoft_headers()
    if not headers:
        return "Microsoft account not connected, sir."

    resp = requests.get(
        f"{GRAPH_BASE}/me/messages",
        headers=headers,
        params={
            "$filter": f"contains(from/emailAddress/address,'{contact}') or contains(from/emailAddress/name,'{contact}')",
            "$top": limit,
            "$select": "from,subject,body"
        }
    )
    messages = resp.json().get("value", [])
    if not messages:
        return f"No emails found from {contact}."

    m = messages[0]
    sender  = m.get("from", {}).get("emailAddress", {}).get("name", "Unknown")
    subject = m.get("subject", "(no subject)")
    body    = m.get("body", {}).get("content", "")
    # Strip HTML
    import re
    body = re.sub(r"<[^>]+>", " ", body)
    body = " ".join(body.split())[:800]
    return f"From {sender}\nSubject: {subject}\n\n{body}"

def outlook_send(to, subject, body):
    headers = microsoft_headers()
    if not headers:
        return "Microsoft account not connected, sir."

    payload = {
        "message": {
            "subject": subject,
            "body": {"contentType": "Text", "content": body},
            "toRecipients": [{"emailAddress": {"address": to}}]
        }
    }
    resp = requests.post(
        f"{GRAPH_BASE}/me/sendMail",
        headers={**headers, "Content-Type": "application/json"},
        json=payload
    )
    if resp.status_code == 202:
        return f"Email sent to {to}, sir."
    return f"Failed to send: {resp.text}"

def outlook_search(query, limit=5):
    headers = microsoft_headers()
    if not headers:
        return "Microsoft account not connected, sir."

    resp = requests.get(
        f"{GRAPH_BASE}/me/messages",
        headers=headers,
        params={"$search": f'"{query}"', "$top": limit,
                "$select": "from,subject,receivedDateTime"}
    )
    messages = resp.json().get("value", [])
    if not messages:
        return f"No emails found for '{query}'."

    results = []
    for m in messages:
        sender  = m.get("from", {}).get("emailAddress", {}).get("name", "Unknown")
        subject = m.get("subject", "(no subject)")
        results.append(f"{sender}: {subject}")
    return "\n".join(results)


# ─────────────────────────────────────────
# ONEDRIVE
# ─────────────────────────────────────────

def onedrive_list_recent(limit=10):
    headers = microsoft_headers()
    if not headers:
        return "Microsoft account not connected, sir."

    resp = requests.get(
        f"{GRAPH_BASE}/me/drive/recent",
        headers=headers,
        params={"$top": limit, "$select": "name,webUrl,lastModifiedDateTime"}
    )
    files = resp.json().get("value", [])
    if not files:
        return "No recent files in OneDrive."

    return "\n".join([f["name"] for f in files])

def onedrive_find(name):
    headers = microsoft_headers()
    if not headers:
        return "Microsoft account not connected, sir."

    resp = requests.get(
        f"{GRAPH_BASE}/me/drive/root/search(q='{name}')",
        headers=headers,
        params={"$select": "name,webUrl"}
    )
    files = resp.json().get("value", [])
    if not files:
        return f"No file named '{name}' found in OneDrive."

    f = files[0]
    return f"Found: {f['name']} — {f.get('webUrl', 'no link')}"


# ─────────────────────────────────────────
# PARSE AND ROUTE
# ─────────────────────────────────────────

def _parse_command(user_message):
    prompt = f"""Parse this Microsoft/Outlook command.

Message: "{user_message}"

Respond with ONLY a JSON object:
{{
    "action": "list_unread" | "read_from" | "send" | "search" | "onedrive_recent" | "onedrive_find",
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

MICROSOFT_KEYWORDS = [
    "outlook", "microsoft email", "office email",
    "onedrive", "one drive", "sharepoint",
    "teams message", "send outlook",
    "school email", "msu email", "university email",
    "unread outlook", "check outlook", "my outlook",
]

def microsoft_action(user_message):
    msg = user_message.lower()
    if not any(kw in msg for kw in MICROSOFT_KEYWORDS):
        return None
    if not is_connected("microsoft"):
        from oauth_manager import microsoft_auth
        auth_result = microsoft_auth()
        if "connected" not in auth_result.lower():
            return auth_result

    try:
        parsed = _parse_command(user_message)
        action = parsed.get("action")

        if action == "list_unread":
            return outlook_list_unread()
        elif action == "read_from" and parsed.get("contact"):
            return outlook_read_from(parsed["contact"])
        elif action == "send" and parsed.get("contact") and parsed.get("body"):
            return outlook_send(parsed["contact"],
                                parsed.get("subject", "From Iris"),
                                parsed["body"])
        elif action == "search" and parsed.get("query"):
            return outlook_search(parsed["query"])
        elif action == "onedrive_recent":
            return onedrive_list_recent()
        elif action == "onedrive_find" and parsed.get("query"):
            return onedrive_find(parsed["query"])

        return None
    except Exception as e:
        print(f"[Microsoft action error: {e}]")
        return None
