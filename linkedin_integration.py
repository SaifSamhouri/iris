"""
LinkedIn integration — profile, posts, and messaging.
Requires LINKEDIN_CLIENT_ID and LINKEDIN_CLIENT_SECRET in .env.
Activate with: "Hey Iris, connect LinkedIn"
"""

import json
import requests
import os
from dotenv import load_dotenv
from oauth_manager import linkedin_headers, is_connected
from capabilities.common import safe_groq_completion

load_dotenv()

LINKEDIN_API = "https://api.linkedin.com/v2"

# ─────────────────────────────────────────
# PROFILE
# ─────────────────────────────────────────

def get_my_profile():
    headers = linkedin_headers()
    if not headers:
        return "LinkedIn not connected, sir."

    resp = requests.get(
        f"{LINKEDIN_API}/userinfo",
        headers=headers
    )
    if resp.status_code != 200:
        return f"Couldn't fetch profile: {resp.text}"

    data = resp.json()
    name  = data.get("name", "Unknown")
    email = data.get("email", "")
    return f"{name} — {email}"

# ─────────────────────────────────────────
# POSTS (UGC Posts)
# ─────────────────────────────────────────

def create_post(text):
    """Post a text update to LinkedIn."""
    headers = linkedin_headers()
    if not headers:
        return "LinkedIn not connected, sir."

    # First get the user URN
    profile_resp = requests.get(f"{LINKEDIN_API}/userinfo", headers=headers)
    if profile_resp.status_code != 200:
        return "Couldn't get profile info."

    sub = profile_resp.json().get("sub", "")
    author = f"urn:li:person:{sub}"

    payload = {
        "author": author,
        "lifecycleState": "PUBLISHED",
        "specificContent": {
            "com.linkedin.ugc.ShareContent": {
                "shareCommentary": {"text": text},
                "shareMediaCategory": "NONE"
            }
        },
        "visibility": {
            "com.linkedin.ugc.MemberNetworkVisibility": "PUBLIC"
        }
    }

    resp = requests.post(
        f"{LINKEDIN_API}/ugcPosts",
        headers={**headers, "Content-Type": "application/json",
                 "X-Restli-Protocol-Version": "2.0.0"},
        json=payload
    )
    if resp.status_code in (200, 201):
        return "Post published to LinkedIn, sir."
    return f"Failed to post: {resp.text}"

def get_recent_posts(limit=5):
    """Get your recent LinkedIn posts."""
    headers = linkedin_headers()
    if not headers:
        return "LinkedIn not connected, sir."

    profile_resp = requests.get(f"{LINKEDIN_API}/userinfo", headers=headers)
    if profile_resp.status_code != 200:
        return "Couldn't get profile info."

    sub = profile_resp.json().get("sub", "")
    author = f"urn:li:person:{sub}"

    resp = requests.get(
        f"{LINKEDIN_API}/ugcPosts",
        headers={**headers, "X-Restli-Protocol-Version": "2.0.0"},
        params={"q": "authors", "authors": f"List({author})", "count": limit}
    )
    posts = resp.json().get("elements", [])
    if not posts:
        return "No recent posts found."

    results = []
    for p in posts[:limit]:
        text = (p.get("specificContent", {})
                  .get("com.linkedin.ugc.ShareContent", {})
                  .get("shareCommentary", {})
                  .get("text", ""))
        results.append(text[:150])
    return "\n\n".join(results)


# ─────────────────────────────────────────
# CONNECTIONS
# ─────────────────────────────────────────

def get_connections(limit=10):
    headers = linkedin_headers()
    if not headers:
        return "LinkedIn not connected, sir."

    resp = requests.get(
        f"{LINKEDIN_API}/connections",
        headers={**headers, "X-Restli-Protocol-Version": "2.0.0"},
        params={"q": "viewer", "start": 0, "count": limit}
    )
    connections = resp.json().get("elements", [])
    if not connections:
        return "No connections found."

    names = []
    for c in connections:
        first = c.get("firstName", {}).get("localized", {})
        last  = c.get("lastName",  {}).get("localized", {})
        name  = f"{list(first.values())[0] if first else ''} {list(last.values())[0] if last else ''}".strip()
        names.append(name)
    return "\n".join(names)


# ─────────────────────────────────────────
# PARSE AND ROUTE
# ─────────────────────────────────────────

def _parse_command(user_message):
    prompt = f"""Parse this LinkedIn command.

Message: "{user_message}"

Respond with ONLY a JSON object:
{{
    "action": "get_profile" | "create_post" | "get_posts" | "get_connections",
    "content": "post text or null"
}}
"""
    resp = safe_groq_completion(
        model="llama-3.1-8b-instant",
        messages=[{"role": "user", "content": prompt}],
        max_tokens=100,
    )
    content = resp.choices[0].message.content.strip()
    if "```" in content:
        content = content.split("```")[1]
        if content.startswith("json"):
            content = content[4:]
    return json.loads(content.strip().strip("`"))

LINKEDIN_KEYWORDS = [
    "linkedin", "linked in", "post on linkedin",
    "linkedin post", "my linkedin", "linkedin profile",
    "linkedin connections",
]

def linkedin_action(user_message):
    msg = user_message.lower()
    if not any(kw in msg for kw in LINKEDIN_KEYWORDS):
        return None
    if not is_connected("linkedin"):
        from oauth_manager import linkedin_auth
        auth_result = linkedin_auth()
        if "connected" not in auth_result.lower():
            return auth_result

    try:
        parsed = _parse_command(user_message)
        action  = parsed.get("action")
        content = parsed.get("content")

        if action == "get_profile":
            return get_my_profile()
        elif action == "create_post" and content:
            return create_post(content)
        elif action == "get_posts":
            return get_recent_posts()
        elif action == "get_connections":
            return get_connections()

        return None
    except Exception as e:
        print(f"[LinkedIn action error: {e}]")
        return None
