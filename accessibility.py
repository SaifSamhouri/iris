"""
macOS Accessibility API — control any app's UI elements.
Click buttons, fill text fields, read UI state, navigate menus.
Uses AppleScript System Events which goes through the Accessibility API.
No extra Python packages needed — just enable Accessibility permissions
for Terminal/Iris in System Settings > Privacy & Security > Accessibility.
"""

import subprocess
import json
import os
from dotenv import load_dotenv
from capabilities.common import safe_groq_completion

load_dotenv()

def _run_applescript(script):
    try:
        result = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True, text=True, timeout=15
        )
        return result.stdout.strip(), result.returncode == 0
    except Exception as e:
        return str(e), False

# ─────────────────────────────────────────
# CORE UI PRIMITIVES
# ─────────────────────────────────────────

def get_frontmost_app():
    script = '''
    tell application "System Events"
        return name of first application process whose frontmost is true
    end tell
    '''
    result, _ = _run_applescript(script)
    return result

def list_ui_elements(app_name, element_type="button"):
    """List all UI elements of a given type in an app's front window."""
    script = f'''
    tell application "System Events"
        tell process "{app_name}"
            try
                return name of every {element_type} of front window
            on error
                return ""
            end try
        end tell
    end tell
    '''
    result, _ = _run_applescript(script)
    return result

def click_button(app_name, button_name):
    script = f'''
    tell application "System Events"
        tell process "{app_name}"
            try
                click button "{button_name}" of front window
                return "clicked"
            on error err
                return "error: " & err
            end try
        end tell
    end tell
    '''
    result, success = _run_applescript(script)
    return success and "clicked" in result

def click_menu_item(app_name, menu_name, item_name):
    script = f'''
    tell application "System Events"
        tell process "{app_name}"
            try
                click menu item "{item_name}" of menu "{menu_name}" of menu bar 1
                return "clicked"
            on error err
                return "error: " & err
            end try
        end tell
    end tell
    '''
    result, _ = _run_applescript(script)
    return "clicked" in result

def set_text_field(app_name, field_index, text):
    """Set text in a text field by its index (1-based)."""
    safe_text = text.replace('"', '\\"')
    script = f'''
    tell application "System Events"
        tell process "{app_name}"
            try
                set value of text field {field_index} of front window to "{safe_text}"
                return "set"
            on error err
                return "error: " & err
            end try
        end tell
    end tell
    '''
    result, _ = _run_applescript(script)
    return "set" in result

def set_text_field_by_name(app_name, field_description, text):
    """Find a text field by description and set its value."""
    safe_text = text.replace('"', '\\"')
    safe_desc = field_description.replace('"', '\\"')
    script = f'''
    tell application "System Events"
        tell process "{app_name}"
            try
                set matchField to null
                repeat with f in text fields of front window
                    if description of f contains "{safe_desc}" then
                        set matchField to f
                        exit repeat
                    end if
                end repeat
                if matchField is not null then
                    set focused of matchField to true
                    set value of matchField to "{safe_text}"
                    return "set"
                else
                    return "not found"
                end if
            on error err
                return "error: " & err
            end try
        end tell
    end tell
    '''
    result, _ = _run_applescript(script)
    return "set" in result

_KEY_CODE_MAP = {
    "space": 49, "return": 36, "enter": 36,
    "tab": 48, "escape": 53, "esc": 53,
    "delete": 51, "backspace": 51, "forwarddelete": 117,
    "up": 126, "down": 125, "left": 123, "right": 124,
    "home": 115, "end": 119, "pageup": 116, "pagedown": 121,
    "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96,
    "f6": 97, "f7": 98, "f8": 100, "f9": 101, "f10": 109,
    "f11": 103, "f12": 111,
}

def press_key(key, modifiers=None):
    """Press a key combination. modifiers: list like ['command', 'shift']"""
    key_lower = key.lower().strip()
    key_code = _KEY_CODE_MAP.get(key_lower)

    if modifiers and isinstance(modifiers, str):
        import ast
        try:
            modifiers = ast.literal_eval(modifiers)
        except Exception:
            modifiers = [modifiers]

    if key_code is not None:
        # Use key code for special keys
        if modifiers:
            mod_str = "{" + ", ".join([f"{m} down" for m in modifiers]) + "}"
            script = f'tell application "System Events" to key code {key_code} using {mod_str}'
        else:
            script = f'tell application "System Events" to key code {key_code}'
    else:
        if modifiers:
            mod_str = "{" + ", ".join([f"{m} down" for m in modifiers]) + "}"
            script = f'tell application "System Events" to keystroke "{key}" using {mod_str}'
        else:
            script = f'tell application "System Events" to keystroke "{key}"'
    _run_applescript(script)

def press_special_key(key_name):
    """Press a special key like return, tab, escape, delete."""
    key_map = {
        "return": "return", "enter": "return",
        "tab": "tab", "escape": "escape", "esc": "escape",
        "delete": "delete", "backspace": "delete",
        "space": "space", "up": "up arrow", "down": "down arrow",
        "left": "left arrow", "right": "right arrow",
    }
    key = key_map.get(key_name.lower(), key_name)
    script = f'tell application "System Events" to key code "{key}"'
    _run_applescript(f'tell application "System Events" to key code (get key code of "{key}")')

def read_ui_text(app_name):
    """Read all visible text content from an app's front window."""
    script = f'''
    tell application "System Events"
        tell process "{app_name}"
            try
                set textContent to ""
                repeat with elem in UI elements of front window
                    try
                        set textContent to textContent & (value of elem) & " "
                    end try
                end repeat
                return textContent
            on error err
                return ""
            end try
        end tell
    end tell
    '''
    result, _ = _run_applescript(script)
    return result[:1000] if result else ""

def scroll_down(app_name, amount=3):
    script = f'''
    tell application "System Events"
        tell process "{app_name}"
            scroll down (front window) by {amount}
        end tell
    end tell
    '''
    _run_applescript(script)

def right_click(app_name, element_name):
    script = f'''
    tell application "System Events"
        tell process "{app_name}"
            right click button "{element_name}" of front window
        end tell
    end tell
    '''
    _run_applescript(script)


def double_click(app_name, element_name):
    """Double-click a UI element in a native macOS app via Accessibility API."""
    script = f'''
    tell application "System Events"
        tell process "{app_name}"
            try
                click button "{element_name}" of front window
                click button "{element_name}" of front window
                return "clicked"
            on error err
                return "error: " & err
            end try
        end tell
    end tell
    '''
    result, _ = _run_applescript(script)
    return "clicked" in result


def hover(app_name, element_name):
    """Hover over a UI element in a native macOS app via Accessibility API."""
    script = f'''
    tell application "System Events"
        tell process "{app_name}"
            try
                tell button "{element_name}" of front window
                    perform action "AXPress"
                end tell
                return "hovered"
            on error err
                return "error: " & err
            end try
        end tell
    end tell
    '''
    result, _ = _run_applescript(script)
    return "hovered" in result

# ─────────────────────────────────────────
# CHROME-SPECIFIC
# ─────────────────────────────────────────

def chrome_execute_js(script_code):
    """Execute JavaScript in the active Chrome tab."""
    safe = script_code.replace('"', '\\"').replace("\n", " ")
    script = f'''
    tell application "Google Chrome"
        execute active tab of front window javascript "{safe}"
    end tell
    '''
    result, _ = _run_applescript(script)
    return result

def chrome_fill_input(selector, value):
    """Fill an input field in Chrome using JavaScript."""
    safe_val = value.replace('"', '\\"')
    js = f'''
    (function() {{
        var el = document.querySelector('{selector}');
        if (el) {{
            el.value = "{safe_val}";
            el.dispatchEvent(new Event('input', {{bubbles: true}}));
            el.dispatchEvent(new Event('change', {{bubbles: true}}));
            return "filled";
        }}
        return "not found";
    }})()
    '''
    return chrome_execute_js(js)

def chrome_click_element(selector):
    """Click a DOM element in Chrome using JavaScript."""
    js = f'''
    (function() {{
        var el = document.querySelector('{selector}');
        if (el) {{ el.click(); return "clicked"; }}
        return "not found";
    }})()
    '''
    return chrome_execute_js(js)

def chrome_get_page_text():
    """Get visible text from the current Chrome tab."""
    js = "document.body.innerText.substring(0, 2000)"
    return chrome_execute_js(js)

def chrome_get_page_url():
    script = '''
    tell application "Google Chrome"
        return URL of active tab of front window
    end tell
    '''
    result, _ = _run_applescript(script)
    return result


# ─────────────────────────────────────────
# AI-POWERED UI AUTOMATION
# ─────────────────────────────────────────

def ai_ui_action(user_message):
    """Let AI figure out what UI action to take based on what's on screen."""
    app = get_frontmost_app()
    buttons = list_ui_elements(app, "button")

    prompt = f"""You are controlling a macOS application via accessibility APIs.

Current app: {app}
Available buttons: {buttons}
User wants to: "{user_message}"

Respond with ONLY a JSON object describing what to do:
{{
    "action": "click_button" | "click_menu" | "type_text" | "press_key" | "chrome_js",
    "app": "{app}",
    "target": "button name or menu path or key name or JS selector",
    "text": "text to type or null",
    "menu": "menu name or null",
    "js": "JavaScript code or null"
}}

Rules:
- click_button: click a UI button in the native app
- click_menu: click File > Save etc.
- type_text: type text into the focused element
- press_key: press a keyboard shortcut like cmd+s
- chrome_js: use JavaScript to interact with a webpage
"""
    resp = safe_groq_completion(
        model="llama-3.1-8b-instant",
        messages=[{"role": "user", "content": prompt}],
        max_tokens=200,
    )
    content = resp.choices[0].message.content.strip()
    if "```" in content:
        content = content.split("```")[1]
        if content.startswith("json"):
            content = content[4:]

    try:
        data = json.loads(content.strip().strip("`"))
        action = data.get("action")
        target = data.get("target", "")
        text   = data.get("text", "")

        if action == "click_button":
            success = click_button(data.get("app", app), target)
            return "Done." if success else f"Couldn't find button '{target}'."
        elif action == "click_menu":
            menu = data.get("menu", "")
            success = click_menu_item(data.get("app", app), menu, target)
            return "Done." if success else f"Couldn't click menu item."
        elif action == "type_text" and text:
            press_key(text)
            return "Typed."
        elif action == "press_key":
            press_key(target)
            return "Done."
        elif action == "chrome_js" and data.get("js"):
            result = chrome_execute_js(data["js"])
            return result or "Done."

    except Exception as e:
        print(f"[Accessibility AI error: {e}]")

    return None

# ─────────────────────────────────────────
# KEYWORD ROUTING
# ─────────────────────────────────────────

ACCESSIBILITY_KEYWORDS = [
    "click the", "click on", "press the button", "hit the button",
    "fill in", "type into", "fill out", "submit the form",
    "click submit", "click save", "click ok", "click cancel",
    "scroll down", "scroll up", "right click",
    "in the app", "in chrome", "on the page",
    "click accept", "click confirm", "click send",
]

def accessibility_action(user_message):
    msg = user_message.lower()
    if not any(kw in msg for kw in ACCESSIBILITY_KEYWORDS):
        return None
    return ai_ui_action(user_message)
