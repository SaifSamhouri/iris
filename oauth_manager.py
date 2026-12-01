"""
Central OAuth manager for all external service integrations.
Handles token storage, refresh, and the local callback server.
"""

import os
import json
import time
import threading
import webbrowser
import urllib.parse
import requests
from dataclasses import dataclass
from typing import Optional
from http.server import HTTPServer, BaseHTTPRequestHandler
from dotenv import load_dotenv

load_dotenv()

TOKENS_FILE = os.path.join(os.path.dirname(__file__), "iris_tokens.json")
CALLBACK_PORT = 9876


def _safe_load_json(content: str) -> dict:
    """Parse JSON tolerating trailing garbage (e.g. from partial writes)."""
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        try:
            decoder = json.JSONDecoder()
            obj, _ = decoder.raw_decode(content.strip())
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
    return {}

CALLBACK_URL = f"http://localhost:{CALLBACK_PORT}/callback"

# ─────────────────────────────────────────
# TOKEN STORAGE
# ─────────────────────────────────────────

def load_tokens():
    if os.path.exists(TOKENS_FILE):
        try:
            with open(TOKENS_FILE, "r") as f:
                content = f.read()
            return _safe_load_json(content)
        except Exception:
            return {}
    return {}

def save_tokens(tokens):
    with open(TOKENS_FILE, "w") as f:
        json.dump(tokens, f, indent=2)

def get_token(service):
    return load_tokens().get(service, {})

def set_token(service, data):
    tokens = load_tokens()
    tokens[service] = data
    save_tokens(tokens)

def is_connected(service):
    token = get_token(service)
    return bool(token.get("access_token"))

def connected_services():
    tokens = load_tokens()
    return [s for s, t in tokens.items() if t.get("access_token")]


# ─────────────────────────────────────────
# LOCAL CALLBACK SERVER
# ─────────────────────────────────────────

@dataclass
class _OAuthState:
    auth_code: Optional[str] = None
    server_instance: Optional[HTTPServer] = None


_oauth_state = _OAuthState()

class _CallbackHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        params = urllib.parse.parse_qs(parsed.query)
        code = params.get("code", [None])[0]
        _oauth_state.auth_code = code

        self.send_response(200)
        self.send_header("Content-type", "text/html")
        self.end_headers()
        self.wfile.write(b"""
        <html><body style='font-family:sans-serif;text-align:center;padding:60px'>
        <h2>Connected successfully.</h2>
        <p>You can close this tab.</p>
        </body></html>
        """)

    def log_message(self, format, *args):
        pass  # silence server logs

def _run_callback_server():
    try:
        server = HTTPServer(("localhost", CALLBACK_PORT), _CallbackHandler)
        _oauth_state.server_instance = server
        server.handle_request()  # handle exactly one request then stop
    except OSError:
        # Port in use — try to kill whatever is on it and retry once
        import subprocess
        subprocess.run(["lsof", "-ti", f":{CALLBACK_PORT}"], capture_output=True)
        pid_result = subprocess.run(
            ["lsof", "-ti", f":{CALLBACK_PORT}"],
            capture_output=True, text=True
        )
        for pid in pid_result.stdout.strip().split("\n"):
            if pid:
                try:
                    subprocess.run(["kill", "-9", pid])
                except Exception:
                    pass
        time.sleep(0.5)
        try:
            server = HTTPServer(("localhost", CALLBACK_PORT), _CallbackHandler)
            _oauth_state.server_instance = server
            server.handle_request()
        except Exception as e:
            print(f"[OAuth] Callback server failed: {e}")

def wait_for_auth_code(auth_url, timeout=120):
    """Open browser to auth_url, start local server, wait for code."""
    _oauth_state.auth_code = None
    t = threading.Thread(target=_run_callback_server, daemon=True)
    t.start()
    webbrowser.open(auth_url)
    print(f"[OAuth] Browser opened. Waiting for authorization...")

    start = time.time()
    while _oauth_state.auth_code is None and time.time() - start < timeout:
        time.sleep(0.5)

    return _oauth_state.auth_code


# ─────────────────────────────────────────
# GOOGLE OAUTH
# ─────────────────────────────────────────

GOOGLE_AUTH_URL    = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL   = "https://oauth2.googleapis.com/token"
GOOGLE_SCOPES = " ".join([
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/drive.readonly",
    "https://www.googleapis.com/auth/calendar",
])

def google_auth():
    client_id     = os.getenv("GOOGLE_CLIENT_ID", "")
    client_secret = os.getenv("GOOGLE_CLIENT_SECRET", "")
    if not client_id or not client_secret:
        return "Add GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET to your .env file first."

    params = {
        "client_id":     client_id,
        "redirect_uri":  CALLBACK_URL,
        "response_type": "code",
        "scope":         GOOGLE_SCOPES,
        "access_type":   "offline",
        "prompt":        "consent",
    }
    auth_url = GOOGLE_AUTH_URL + "?" + urllib.parse.urlencode(params)
    code = wait_for_auth_code(auth_url)
    if not code:
        return "Authorization timed out."

    resp = requests.post(GOOGLE_TOKEN_URL, data={
        "code":          code,
        "client_id":     client_id,
        "client_secret": client_secret,
        "redirect_uri":  CALLBACK_URL,
        "grant_type":    "authorization_code",
    })
    data = resp.json()
    if "access_token" not in data:
        return f"Token exchange failed: {data}"

    data["client_id"]     = client_id
    data["client_secret"] = client_secret
    data["expires_at"]    = time.time() + data.get("expires_in", 3600)
    set_token("google", data)
    return "Google connected, sir."

def google_refresh():
    token = get_token("google")
    if not token.get("refresh_token"):
        return False
    resp = requests.post(GOOGLE_TOKEN_URL, data={
        "refresh_token": token["refresh_token"],
        "client_id":     token["client_id"],
        "client_secret": token["client_secret"],
        "grant_type":    "refresh_token",
    })
    data = resp.json()
    if "access_token" in data:
        token["access_token"] = data["access_token"]
        token["expires_at"]   = time.time() + data.get("expires_in", 3600)
        set_token("google", token)
        return True
    return False

def google_headers():
    token = get_token("google")
    if not token:
        return None
    if time.time() > token.get("expires_at", 0) - 60:
        if not google_refresh():
            return None
        token = get_token("google")
    return {"Authorization": f"Bearer {token['access_token']}"}


# ─────────────────────────────────────────
# MICROSOFT OAUTH
# ─────────────────────────────────────────

MICROSOFT_AUTH_URL  = "https://login.microsoftonline.com/common/oauth2/v2.0/authorize"
MICROSOFT_TOKEN_URL = "https://login.microsoftonline.com/common/oauth2/v2.0/token"
MICROSOFT_SCOPES = " ".join([
    "offline_access",
    "Mail.ReadWrite",
    "Mail.Send",
    "Files.Read",
    "Calendars.ReadWrite",
])

def microsoft_auth():
    client_id     = os.getenv("MICROSOFT_CLIENT_ID", "")
    client_secret = os.getenv("MICROSOFT_CLIENT_SECRET", "")
    if not client_id or not client_secret:
        return "Add MICROSOFT_CLIENT_ID and MICROSOFT_CLIENT_SECRET to your .env file first."

    params = {
        "client_id":     client_id,
        "redirect_uri":  CALLBACK_URL,
        "response_type": "code",
        "scope":         MICROSOFT_SCOPES,
        "prompt":        "consent",
    }
    auth_url = MICROSOFT_AUTH_URL + "?" + urllib.parse.urlencode(params)
    code = wait_for_auth_code(auth_url)
    if not code:
        return "Authorization timed out."

    resp = requests.post(MICROSOFT_TOKEN_URL, data={
        "code":          code,
        "client_id":     client_id,
        "client_secret": client_secret,
        "redirect_uri":  CALLBACK_URL,
        "grant_type":    "authorization_code",
        "scope":         MICROSOFT_SCOPES,
    })
    data = resp.json()
    if "access_token" not in data:
        return f"Token exchange failed: {data}"

    data["client_id"]     = client_id
    data["client_secret"] = client_secret
    data["expires_at"]    = time.time() + data.get("expires_in", 3600)
    set_token("microsoft", data)
    return "Microsoft connected, sir."

def microsoft_refresh():
    token = get_token("microsoft")
    if not token.get("refresh_token"):
        return False
    resp = requests.post(MICROSOFT_TOKEN_URL, data={
        "refresh_token": token["refresh_token"],
        "client_id":     token["client_id"],
        "client_secret": token["client_secret"],
        "grant_type":    "refresh_token",
        "scope":         MICROSOFT_SCOPES,
    })
    data = resp.json()
    if "access_token" in data:
        token["access_token"] = data["access_token"]
        token["expires_at"]   = time.time() + data.get("expires_in", 3600)
        set_token("microsoft", token)
        return True
    return False

def microsoft_headers():
    token = get_token("microsoft")
    if not token:
        return None
    if time.time() > token.get("expires_at", 0) - 60:
        if not microsoft_refresh():
            return None
        token = get_token("microsoft")
    return {"Authorization": f"Bearer {token['access_token']}"}


# ─────────────────────────────────────────
# DISCORD OAUTH
# ─────────────────────────────────────────

DISCORD_AUTH_URL  = "https://discord.com/api/oauth2/authorize"
DISCORD_TOKEN_URL = "https://discord.com/api/oauth2/token"
DISCORD_SCOPES    = "identify guilds messages.read"

def discord_auth():
    client_id     = os.getenv("DISCORD_CLIENT_ID", "")
    client_secret = os.getenv("DISCORD_CLIENT_SECRET", "")
    if not client_id or not client_secret:
        return "Add DISCORD_CLIENT_ID and DISCORD_CLIENT_SECRET to your .env file first."

    params = {
        "client_id":     client_id,
        "redirect_uri":  CALLBACK_URL,
        "response_type": "code",
        "scope":         DISCORD_SCOPES,
    }
    auth_url = DISCORD_AUTH_URL + "?" + urllib.parse.urlencode(params)
    code = wait_for_auth_code(auth_url)
    if not code:
        return "Authorization timed out."

    resp = requests.post(DISCORD_TOKEN_URL, data={
        "code":          code,
        "client_id":     client_id,
        "client_secret": client_secret,
        "redirect_uri":  CALLBACK_URL,
        "grant_type":    "authorization_code",
        "scope":         DISCORD_SCOPES,
    }, headers={"Content-Type": "application/x-www-form-urlencoded"})
    data = resp.json()
    if "access_token" not in data:
        return f"Token exchange failed: {data}"

    data["client_id"]     = client_id
    data["client_secret"] = client_secret
    data["expires_at"]    = time.time() + data.get("expires_in", 604800)
    # Also store bot token if present in env
    bot_token = os.getenv("DISCORD_BOT_TOKEN", "")
    if bot_token:
        data["bot_token"] = bot_token
    set_token("discord", data)
    return "Discord connected, sir."

def discord_refresh():
    token = get_token("discord")
    if not token.get("refresh_token"):
        return False
    resp = requests.post(DISCORD_TOKEN_URL, data={
        "refresh_token": token["refresh_token"],
        "client_id":     token["client_id"],
        "client_secret": token["client_secret"],
        "grant_type":    "refresh_token",
    }, headers={"Content-Type": "application/x-www-form-urlencoded"})
    data = resp.json()
    if "access_token" in data:
        token["access_token"] = data["access_token"]
        token["expires_at"]   = time.time() + data.get("expires_in", 604800)
        set_token("discord", token)
        return True
    return False

def discord_headers():
    token = get_token("discord")
    if not token:
        return None
    if time.time() > token.get("expires_at", 0) - 60:
        if not discord_refresh():
            return None
        token = get_token("discord")
    return {"Authorization": f"Bearer {token['access_token']}"}


# ─────────────────────────────────────────
# LINKEDIN OAUTH
# ─────────────────────────────────────────

LINKEDIN_AUTH_URL  = "https://www.linkedin.com/oauth/v2/authorization"
LINKEDIN_TOKEN_URL = "https://www.linkedin.com/oauth/v2/accessToken"
LINKEDIN_SCOPES    = "openid profile email w_member_social"

def linkedin_auth():
    client_id     = os.getenv("LINKEDIN_CLIENT_ID", "")
    client_secret = os.getenv("LINKEDIN_CLIENT_SECRET", "")
    if not client_id or not client_secret:
        return "Add LINKEDIN_CLIENT_ID and LINKEDIN_CLIENT_SECRET to your .env file first."

    params = {
        "client_id":     client_id,
        "redirect_uri":  CALLBACK_URL,
        "response_type": "code",
        "scope":         LINKEDIN_SCOPES,
        "state":         "iris_auth",
    }
    auth_url = LINKEDIN_AUTH_URL + "?" + urllib.parse.urlencode(params)
    code = wait_for_auth_code(auth_url)
    if not code:
        return "Authorization timed out."

    resp = requests.post(LINKEDIN_TOKEN_URL, data={
        "code":          code,
        "client_id":     client_id,
        "client_secret": client_secret,
        "redirect_uri":  CALLBACK_URL,
        "grant_type":    "authorization_code",
    }, headers={"Content-Type": "application/x-www-form-urlencoded"})
    data = resp.json()
    if "access_token" not in data:
        return f"Token exchange failed: {data}"

    data["client_id"]     = client_id
    data["client_secret"] = client_secret
    data["expires_at"]    = time.time() + data.get("expires_in", 5183944)
    set_token("linkedin", data)
    return "LinkedIn connected, sir."

def linkedin_headers():
    token = get_token("linkedin")
    if not token:
        return None
    return {"Authorization": f"Bearer {token['access_token']}"}


# ─────────────────────────────────────────
# CONNECT COMMAND (voice-triggered)
# ─────────────────────────────────────────

AUTH_TRIGGERS = [
    "connect my google", "connect google", "connect to google", "link google", "authorize google",
    "connect my microsoft", "connect microsoft", "connect to microsoft", "link microsoft", "link outlook",
    "connect discord", "link discord", "authorize discord", "connect to discord",
    "connect linkedin", "link linkedin", "authorize linkedin", "connect to linkedin",
    "what accounts", "what's connected", "whats connected",
    "disconnect", "which services",
]

def oauth_action(user_message):
    msg = user_message.lower()
    if not any(t in msg for t in AUTH_TRIGGERS):
        return None

    if "what" in msg and "connect" in msg or "which" in msg or "accounts" in msg or "services" in msg:
        services = connected_services()
        if not services:
            return "No external accounts connected yet, sir."
        return f"Connected: {', '.join(services)}."

    if "google" in msg:
        return google_auth()
    if "microsoft" in msg or "outlook" in msg:
        return microsoft_auth()
    if "discord" in msg:
        return discord_auth()
    if "linkedin" in msg:
        return linkedin_auth()

    return None
