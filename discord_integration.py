"""
Discord integration — send/read DMs and channel messages.
Requires DISCORD_CLIENT_ID, DISCORD_CLIENT_SECRET, and DISCORD_BOT_TOKEN in .env.
Activate with: "Hey Iris, connect Discord"
"""

import json
import requests
import os
from dotenv import load_dotenv
from oauth_manager import is_connected, get_token
from capabilities.common import safe_groq_completion

load_dotenv()

DISCORD_API = "https://discord.com/api/v10"

def _bot_headers():
    """Bot token gives broader access than user OAuth for messaging."""
    token = get_token("discord")
    bot_token = token.get("bot_token") or os.getenv("DISCORD_BOT_TOKEN", "")
    if bot_token:
        return {"Authorization": f"Bot {bot_token}"}
    # Fall back to user OAuth token
    access = token.get("access_token")
    if access:
        return {"Authorization": f"Bearer {access}"}
    return None

# ─────────────────────────────────────────
# USER INFO
# ─────────────────────────────────────────

def get_my_user():
    token = get_token("discord")
    access = token.get("access_token")
    if not access:
        return None
    resp = requests.get(
        f"{DISCORD_API}/@me",
        headers={"Authorization": f"Bearer {access}"}
    )
    return resp.json() if resp.status_code == 200 else None

# ─────────────────────────────────────────
# DMs
# ─────────────────────────────────────────

def get_dm_channel(user_id):
    """Create or get existing DM channel with a user."""
    headers = _bot_headers()
    if not headers:
        return None
    resp = requests.post(
        f"{DISCORD_API}/users/@me/channels",
        headers={**headers, "Content-Type": "application/json"},
        json={"recipient_id": user_id}
    )
    return resp.json().get("id") if resp.status_code == 200 else None

def send_dm(user_id, message):
    headers = _bot_headers()
    if not headers:
        return "Discord not connected, sir."
    channel_id = get_dm_channel(user_id)
    if not channel_id:
        return "Couldn't open DM channel."
    resp = requests.post(
        f"{DISCORD_API}/channels/{channel_id}/messages",
        headers={**headers, "Content-Type": "application/json"},
        json={"content": message}
    )
    return "Message sent." if resp.status_code == 200 else f"Failed: {resp.text}"

def send_channel_message(channel_id, message):
    headers = _bot_headers()
    if not headers:
        return "Discord not connected, sir."
    resp = requests.post(
        f"{DISCORD_API}/channels/{channel_id}/messages",
        headers={**headers, "Content-Type": "application/json"},
        json={"content": message}
    )
    return "Message sent." if resp.status_code == 200 else f"Failed: {resp.text}"

def get_channel_messages(channel_id, limit=5):
    headers = _bot_headers()
    if not headers:
        return "Discord not connected, sir."
    resp = requests.get(
        f"{DISCORD_API}/channels/{channel_id}/messages",
        headers=headers,
        params={"limit": limit}
    )
    messages = resp.json() if resp.status_code == 200 else []
    if not messages:
        return "No messages found."
    results = []
    for m in messages:
        author  = m.get("author", {}).get("username", "Unknown")
        content = m.get("content", "")[:200]
        results.append(f"{author}: {content}")
    return "\n".join(results)

def get_guilds():
    """List servers the bot is in."""
    headers = _bot_headers()
    if not headers:
        return "Discord not connected, sir."
    resp = requests.get(f"{DISCORD_API}/users/@me/guilds", headers=headers)
    guilds = resp.json() if resp.status_code == 200 else []
    if not guilds:
        return "No servers found."
    return "\n".join([g["name"] for g in guilds[:10]])


# ─────────────────────────────────────────
# PARSE AND ROUTE
# ─────────────────────────────────────────

def _parse_command(user_message):
    prompt = f"""Parse this Discord command.

Message: "{user_message}"

Respond with ONLY a JSON object:
{{
    "action": "send_dm" | "send_channel" | "read_channel" | "list_servers",
    "target": "username, user ID, channel name, or channel ID or null",
    "message": "message text to send or null"
}}

Rules:
- "message X on discord", "DM X on discord" → send_dm, target=X
- "send to #channel" → send_channel
- "read #channel", "what's in #channel" → read_channel
- "what servers", "my discord servers" → list_servers
"""
    resp = safe_groq_completion(
        model="llama-3.1-8b-instant",
        messages=[{"role": "user", "content": prompt}],
        max_tokens=120,
    )
    content = resp.choices[0].message.content.strip()
    if "```" in content:
        content = content.split("```")[1]
        if content.startswith("json"):
            content = content[4:]
    return json.loads(content.strip().strip("`"))

DISCORD_KEYWORDS = [
    "discord", "dm on discord", "message on discord",
    "send discord", "discord message", "discord server",
    "discord channel",
]

def discord_action(user_message):
    msg = user_message.lower()
    if not any(kw in msg for kw in DISCORD_KEYWORDS):
        return None
    if not is_connected("discord") and not os.getenv("DISCORD_BOT_TOKEN"):
        from oauth_manager import discord_auth
        auth_result = discord_auth()
        if "connected" not in auth_result.lower():
            return auth_result

    try:
        parsed = _parse_command(user_message)
        action = parsed.get("action")
        target  = parsed.get("target") or ""
        message = parsed.get("message") or ""

        if action == "list_servers":
            return get_guilds()
        elif action == "send_dm" and target and message:
            # target is user ID or username — for now require user ID
            return send_dm(target, message)
        elif action == "send_channel" and target and message:
            return send_channel_message(target, message)
        elif action == "read_channel" and target:
            return get_channel_messages(target)

        return None
    except Exception as e:
        print(f"[Discord action error: {e}]")
        return None
