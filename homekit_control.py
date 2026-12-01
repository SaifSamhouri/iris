import os
import json
import subprocess

from capabilities.common import safe_groq_completion

_STATE_FILE = os.path.join(os.path.dirname(__file__), ".iris_light_color")
_BRIGHTNESS_FILE = os.path.join(os.path.dirname(__file__), ".iris_light_brightness")

_COLORS = {"red", "orange", "yellow", "green", "teal", "blue", "purple", "pink", "white", "normal"}
_BRIGHTNESS_LEVELS = {"dim", "medium", "bright"}

SHORTCUTS = {
    "on":      "Iris Light On",
    "off":     "Iris Light Off",
    "dim":     "Iris Set Dim",
    "medium":  "Iris Light Medium",
    "bright":  "Iris Light Bright",
    "red":     "Iris Light Red",
    "orange":  "Iris Light Orange",
    "yellow":  "Iris Light Yellow",
    "green":   "Iris Light Green",
    "teal":    "Iris Light Teal",
    "blue":    "Iris Light Blue",
    "purple":  "Iris Light Purple",
    "pink":    "Iris Light Pink",
    "white":   "Iris Light White",
    "normal":  "Iris Light Normal",
}

# Color-aware brightness shortcuts: "Iris Light Red Dim", etc.
# Naming: Iris Light {Color Title} {Level Title}
def _color_brightness_shortcut(color, level):
    return f"Iris Light {color.title()} {level.title()}"

def _save_color(color):
    try:
        with open(_STATE_FILE, "w") as f:
            f.write(color)
    except Exception:
        pass

def _load_color():
    try:
        with open(_STATE_FILE) as f:
            c = f.read().strip().lower()
            return c if c in _COLORS else None
    except Exception:
        return None

def _clear_color():
    try:
        os.remove(_STATE_FILE)
    except Exception:
        pass

def _save_brightness(level):
    try:
        with open(_BRIGHTNESS_FILE, "w") as f:
            f.write(level)
    except Exception:
        pass

def _load_brightness():
    try:
        with open(_BRIGHTNESS_FILE) as f:
            b = f.read().strip().lower()
            return b if b in _BRIGHTNESS_LEVELS else None
    except Exception:
        return None

def run_shortcut(name):
    try:
        import urllib.parse
        url = f"shortcuts://run-shortcut?name={urllib.parse.quote(name)}"
        subprocess.Popen(["open", url],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception as e:
        print(f"[HomeKit error: {e}]")
        return False

def parse_light_command(user_message):
    prompt = f"""The user is controlling a smart light. Extract the color and/or brightness from their request.

Colors: red, orange, yellow, green, teal, blue, purple, pink, white, normal
Brightness: dim, medium, bright
Actions: on, off

User said: "{user_message}"

Rules for color:
- "tealish green" → teal, "deep ocean blue" → blue, "fire" → red, "lavender" → purple
- "coral" → pink, "gold" → yellow, "forest" → green, "warm"/"sunset" → orange
- "cool"/"daylight" → white, "normal"/"default"/"back to normal" → normal
- If no color mentioned, set color to null

Rules for brightness:
- "dim"/"dimmer"/"low"/"dark" → dim
- "medium"/"mid" → medium
- "bright"/"full"/"max"/"all the way up" → bright
- If no brightness mentioned, set brightness to null

Rules for action:
- "turn on"/"switch on" → on
- "turn off"/"switch off" → off
- Otherwise set action to null

Respond with ONLY a JSON object:
{{"color": "color preset or null", "brightness": "brightness preset or null", "action": "on/off or null", "description": "short human-readable description"}}
"""
    response = safe_groq_completion(
        model="llama-3.1-8b-instant",
        messages=[{"role": "user", "content": prompt}],
        max_tokens=80,
    )
    content = response.choices[0].message.content.strip()
    if "```" in content:
        content = content.split("```")[1]
        if content.startswith("json"):
            content = content[4:]
    return json.loads(content.strip().strip("`"))


LIGHT_KEYWORDS = [
    "light", "lights", "lamp", "bedroom", "slutty",
    "dim", "dimmer", "brighten", "brighter", "brightness",
    "turn on", "turn off", "switch on", "switch off",
    "color", "colour", "hue", "make it", "set it to",
    "glow", "ambiance", "vibe", "mood"
]

_HOMEKIT_EXCLUSIONS = [
    "do not disturb", "dnd", "notifications", "focus mode", "focus session",
    "silent", "airplane", "bluetooth", "wifi", "battery", "volume", "brightness",
    "turn on do not", "turn off do not",
]

def homekit_action(user_message):
    msg = user_message.lower()

    if not any(kw in msg for kw in LIGHT_KEYWORDS):
        return None

    if any(ex in msg for ex in _HOMEKIT_EXCLUSIONS):
        return None

    try:
        parsed = parse_light_command(user_message)
        color = (parsed.get("color") or "").lower().strip() or None
        brightness = (parsed.get("brightness") or "").lower().strip() or None
        action = (parsed.get("action") or "").lower().strip() or None
        description = parsed.get("description", "")

        if color and color not in _COLORS:
            color = None
        if brightness and brightness not in _BRIGHTNESS_LEVELS:
            brightness = None

        # Nothing useful parsed
        if not color and not brightness and action not in ("on", "off"):
            return None

        # on/off
        if action == "off":
            _clear_color()
            run_shortcut(SHORTCUTS["off"])
            return "Light's off."
        if action == "on":
            run_shortcut(SHORTCUTS["on"])
            return "Light's on."

        # Resolve effective color and brightness
        effective_color = color if color else _load_color()
        effective_brightness = brightness if brightness else _load_brightness()

        # Save new state
        if color:
            _save_color(color)
        if brightness:
            _save_brightness(brightness)

        # Run the right shortcut
        if effective_color and effective_brightness:
            shortcut = _color_brightness_shortcut(effective_color, effective_brightness)
        elif effective_color:
            shortcut = SHORTCUTS.get(effective_color, f"Iris Light {effective_color.title()}")
        elif effective_brightness:
            shortcut = SHORTCUTS.get(effective_brightness)
        else:
            return None

        print(f"[HomeKit] → {shortcut}", flush=True)
        run_shortcut(shortcut)

        if brightness and not color:
            if brightness == "dim":
                return "Dimmed the light."
            elif brightness == "medium":
                return "Set to medium brightness."
            else:
                return "Full brightness."

        return f"Light set to {description}." if description else "Done."

    except Exception as e:
        print(f"[HomeKit error: {e}]")
        return None
