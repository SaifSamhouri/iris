import base64
import os
import subprocess
import tempfile

from capabilities.common import safe_groq_completion


def _claude_vision(image_data: str, mime: str, user_message: str, app_hint: str) -> str:
    """Send screenshot to Claude for vision analysis using the user's actual question."""
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        raise RuntimeError("No ANTHROPIC_API_KEY")
    import anthropic
    client = anthropic.Anthropic(api_key=api_key)
    system = (
        "You are Iris, a personal AI assistant. The user has asked you to look at their screen. "
        "Answer their question directly and concisely based on what you see. "
        f"{app_hint} Keep your response under 4 sentences unless more detail is clearly needed."
    )
    response = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=600,
        system=system,
        messages=[{
            "role": "user",
            "content": [
                {"type": "image", "source": {"type": "base64", "media_type": mime, "data": image_data}},
                {"type": "text", "text": user_message},
            ],
        }],
    )
    return response.content[0].text.strip()


def get_frontmost_app():
    """Returns the name of the currently active app. Fast (~50ms)."""
    try:
        result = subprocess.run(
            [
                "osascript",
                "-e",
                'tell application "System Events" to get name of first process whose frontmost is true',
            ],
            capture_output=True,
            text=True,
            timeout=3,
        )
        return result.stdout.strip() or None
    except Exception:
        return None


def screen_awareness(user_message, auto_context=False):
    """Take a screenshot and describe it using Groq vision."""
    msg = user_message.lower()

    active_app = get_frontmost_app()
    app_hint = f" The user is currently in {active_app}." if active_app else ""

    fd_png, png_path = tempfile.mkstemp(suffix=".png")
    os.close(fd_png)
    fd_jpg, jpg_path = tempfile.mkstemp(suffix=".jpg")
    os.close(fd_jpg)

    try:
        subprocess.run(["screencapture", "-x", png_path], capture_output=True)

        # Convert to compressed JPEG — Retina PNGs are too large for the API even after resize
        sips = subprocess.run(
            ["sips", "-Z", "1920", "-s", "format", "jpeg", "-s", "formatOptions", "90",
             png_path, "--out", jpg_path],
            capture_output=True,
        )
        if sips.returncode == 0 and os.path.getsize(jpg_path) > 0:
            use_path, mime = jpg_path, "image/jpeg"
        else:
            # Fall back to resized PNG
            subprocess.run(["sips", "-Z", "1920", png_path], capture_output=True)
            use_path, mime = png_path, "image/png"

        if os.path.getsize(use_path) == 0:
            return "Couldn't capture the screen right now."

        with open(use_path, "rb") as f:
            raw_bytes = f.read()
        image_data = base64.b64encode(raw_bytes).decode("utf-8")
    finally:
        for p in (png_path, jpg_path):
            try:
                os.remove(p)
            except Exception:
                pass

    if any(
        w in msg
        for w in [
            "error",
            "bug",
            "broken",
            "not working",
            "crash",
            "exception",
            "traceback",
        ]
    ):
        prompt = (
            "Look at this screen and identify any error messages, exceptions, or issues visible. "
            f"Describe what the error is and where it appears.{app_hint}"
        )
    elif any(w in msg for w in ["code", "function", "variable", "class", "script", "program"]):
        prompt = (
            "Look at this screen and describe the code or programming content visible. "
            f"What language, what it's doing, and any notable details.{app_hint}"
        )
    elif any(w in msg for w in ["read", "transcribe", "what does it say", "copy this"]):
        prompt = f"Read and transcribe all visible text on this screen exactly as it appears.{app_hint}"
    elif any(w in msg for w in ["summarize", "summary", "what am i reading", "article", "page"]):
        prompt = f"Summarize what's on this screen in 2-3 concise sentences.{app_hint}"
    elif any(w in msg for w in ["what app", "what's open", "what program"]):
        prompt = f"What application and content is visible on this screen?{app_hint}"
    elif auto_context:
        prompt = (
            "Briefly describe what's on this screen in 1-2 sentences so an AI assistant can understand "
            f"what the user is working on.{app_hint}"
        )
    else:
        prompt = (
            f"Describe what's on this screen in 2-3 sentences max. Be brief and direct.{app_hint}"
        )

    try:
        return _claude_vision(image_data, mime, user_message, app_hint)
    except Exception as e:
        print(f"[Screen] Claude vision failed ({e}), falling back to Groq")
        try:
            response = safe_groq_completion(
                model="meta-llama/llama-4-scout-17b-16e-instruct",
                messages=[{
                    "role": "user",
                    "content": [
                        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{image_data}"}},
                        {"type": "text", "text": prompt},
                    ],
                }],
                max_tokens=400,
            )
            return response.choices[0].message.content.strip()
        except Exception as e2:
            print(f"[Screen awareness error: {e2}]")
            return "Couldn't analyze the screen right now."


SCREEN_KEYWORDS = [
    "my screen",
    "what am i looking at",
    "what am i reading",
    "read my screen",
    "describe my screen",
    "what's open",
    "what app is open",
    "what app am i in",
    "summarize what's on",
    "what does my screen say",
    "look at my screen",
    "can you see my screen",
    "what am i working on",
    "what is this",
    "what's this",
    "what does this say",
    "what does this mean",
    "explain what i'm looking at",
    "can you see this",
    "this error",
    "this code",
    "this text",
    "this page",
    "this email",
    "what's on screen",
    "whats on screen",
]


SCREEN_AUTO_TRIGGERS = [
    "this error",
    "this code",
    "this text",
    "this page",
    "what is this",
    "what's this",
    "can you see this",
    "what am i working on",
    "what am i looking at",
    "help me with this",
    "explain this to me",
    "what does this mean",
    "what does this say",
]


def screen_action(user_message, auto_context=False):
    msg = user_message.lower()
    if not auto_context and not any(kw in msg for kw in SCREEN_KEYWORDS):
        return None
    print("[Iris analyzing screen...]")
    return screen_awareness(user_message, auto_context=auto_context)
