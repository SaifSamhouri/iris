"""
Screen control capabilities for Iris — click, type, scroll, press keys.

Uses PyAutoGUI for all mouse/keyboard interactions.
Requires: pip install pyautogui pillow
Requires: Accessibility permission for the process running Iris.
  → System Settings → Privacy & Security → Accessibility → add Terminal (or Iris)
"""

import base64
import json
import logging
import os
import subprocess
import time
from typing import Optional

logger = logging.getLogger("iris.screen_control")

_PERM_ERROR = (
    "Screen control needs Accessibility permission. "
    "Go to System Settings → Privacy & Security → Accessibility and add Iris."
)

_SCREENSHOT_PATH = "/tmp/iris_screen_find.png"
_SCREENSHOT_JPG  = "/tmp/iris_screen_find.jpg"


def _pg():
    """Lazy import of pyautogui with FAILSAFE and short PAUSE."""
    try:
        import pyautogui
        pyautogui.FAILSAFE = True
        pyautogui.PAUSE = 0.05
        return pyautogui
    except Exception as exc:
        raise RuntimeError(f"PyAutoGUI unavailable: {exc}") from exc


def _is_perm_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return "accessibility" in msg or "axuielement" in msg or "CGError" in str(exc)


def _logical_size() -> tuple:
    """
    Return (width, height) in logical points — the coordinate space
    pyautogui.click() operates in on macOS.

    screencapture captures at physical (Retina 2×) pixels; AppKit.NSScreen
    returns logical points. Using pyautogui.size() alone is unreliable because
    on some macOS+Python combos it returns physical pixels instead of logical.
    AppKit is the authoritative source.
    """
    try:
        import AppKit
        frame = AppKit.NSScreen.mainScreen().frame()
        return int(frame.size.width), int(frame.size.height)
    except Exception:
        return _pg().size()


def click_at(x: int, y: int) -> str:
    """Click at absolute screen coordinates."""
    try:
        _pg().click(int(x), int(y))
        return f"Clicked at ({x}, {y})."
    except Exception as exc:
        if _is_perm_error(exc):
            return _PERM_ERROR
        return f"Click failed: {exc}"


def type_text(text: str, interval: float = 0.05) -> str:
    """Type text at the current cursor position.

    Uses clipboard paste so special characters (!, @, #, $, etc.) are preserved —
    critical for passwords. Falls back to typewrite if pyperclip is unavailable.
    """
    try:
        pg = _pg()
        try:
            import pyperclip
            import pyautogui
            pyperclip.copy(str(text))
            pg.hotkey("command", "v")
        except ImportError:
            # pyperclip not installed — fall back to typewrite (drops special chars)
            pg.typewrite(str(text), interval=interval)
        return "Typed."
    except Exception as exc:
        if _is_perm_error(exc):
            return _PERM_ERROR
        return f"Type failed: {exc}"


def scroll(direction: str, amount: int = 10) -> str:
    """Scroll in the given direction. direction: up / down / left / right."""
    try:
        pg = _pg()
        d = (direction or "").lower().strip()
        if d == "up":
            pg.scroll(amount)
        elif d == "down":
            pg.scroll(-amount)
        elif d == "left":
            pg.hscroll(-amount)
        elif d == "right":
            pg.hscroll(amount)
        else:
            return f"Unknown scroll direction '{direction}'. Use up, down, left, or right."
        return f"Scrolled {direction}."
    except Exception as exc:
        if _is_perm_error(exc):
            return _PERM_ERROR
        return f"Scroll failed: {exc}"


def press_key(key: str) -> str:
    """Press a single key: enter, tab, escape, space, or any arrow key."""
    try:
        _pg().press(key.lower().strip())
        return f"Pressed {key}."
    except Exception as exc:
        if _is_perm_error(exc):
            return _PERM_ERROR
        return f"Key press failed: {exc}"


def find_and_click(description: str, verify: bool = True) -> str:
    """
    Find a UI element described in plain English and click it.

    Uses the shared locator pipeline for vision-based element finding.
    If verify=True, performs closed-loop verification with retry logic.

    Args:
        description: Plain English description of the element to click
        verify: If True, verifies the click succeeded with vision check

    Returns:
        Success/failure message
    """
    from retry_utils import retry_with_backoff

    def _attempt_click():
        px, py = _locate_element(description)
        if px is None or py is None:
            raise ValueError(f"Couldn't find '{description}' on screen.")

        pg = _pg()
        pg.click(px, py)
        return f"Clicked '{description}' at ({px}, {py})."

    try:
        # First attempt
        result = _attempt_click()

        if not verify:
            return result

        # Verify the action succeeded
        time.sleep(0.3)  # Brief pause for UI to update
        verification = verify_action(f"clicked {description} or button activated")

        # Check if verification indicates failure
        if any(word in verification.lower() for word in ["error", "failed", "couldn't", "not found", "blocked"]):
            logger.warning("find_and_click verification failed: %s, retrying...", verification)
            # Retry with backoff
            result = retry_with_backoff(
                _attempt_click,
                max_retries=3,
                initial_delay=0.5,
                backoff_factor=2.0,
                retry_on=(ValueError, Exception),
            )
            # Re-verify after successful retry
            time.sleep(0.3)
            verification = verify_action(f"clicked {description} or button activated")
            return f"{result} Verified: {verification}"

        return f"{result} Verified: {verification}"

    except ValueError as exc:
        return str(exc)
    except Exception as exc:
        if _is_perm_error(exc):
            return _PERM_ERROR
        logger.warning("find_and_click error: %s", exc)
        return f"Couldn't click '{description}': {exc}"


def find_and_click_with_fallback(description: str, app_hint: Optional[str] = None) -> str:
    """
    Find and click with multi-strategy fallback chain.

    Strategy order:
      1. OCR text-anchor (fast, deterministic)
      2. Vision model coordinate guess (API fallback)
      3. Accessibility API (application-logic level)
      4. Keyboard navigation (Tab/arrow keys)
      5. Ask user for manual intervention

    Args:
        description: Plain English description of the element to click
        app_hint: Optional app name for Accessibility API fallback

    Returns:
        Success/failure message
    """
    methods_tried = []

    # Method 1: OCR text-anchor (already tried in _locate_element, but we'll be explicit)
    try:
        from capabilities.ocr import find_text_on_screen
        coords = find_text_on_screen(description)
        if coords:
            px, py = coords
            _pg().click(px, py)
            time.sleep(0.2)
            verification = verify_action(f"clicked {description}")
            if "error" not in verification.lower() and "failed" not in verification.lower():
                methods_tried.append("OCR")
                return f"Clicked '{description}' via OCR at ({px}, {py}). Verified: {verification}"
            methods_tried.append("OCR (verification failed)")
    except Exception as e:
        logger.debug("OCR fallback failed: %s", e)
        methods_tried.append(f"OCR ({e})")

    # Method 2: Vision model (standard _locate_element)
    try:
        px, py = _locate_element(description)
        if px is not None and py is not None:
            _pg().click(px, py)
            time.sleep(0.2)
            verification = verify_action(f"clicked {description}")
            if "error" not in verification.lower() and "failed" not in verification.lower():
                methods_tried.append("Vision")
                return f"Clicked '{description}' via vision at ({px}, {py}). Verified: {verification}"
            methods_tried.append("Vision (verification failed)")
    except Exception as e:
        logger.debug("Vision fallback failed: %s", e)
        methods_tried.append(f"Vision ({e})")

    # Method 3: Accessibility API (requires app_hint)
    if app_hint:
        try:
            result = click_by_accessibility(app_hint, description)
            if "clicked" in result.lower() and "not found" not in result.lower():
                methods_tried.append("Accessibility")
                return f"{result} Methods tried: {', '.join(methods_tried)}"
            methods_tried.append(f"Accessibility ({result})")
        except Exception as e:
            logger.debug("Accessibility fallback failed: %s", e)
            methods_tried.append(f"Accessibility ({e})")

    # Method 4: Keyboard navigation (Tab to find element)
    tabs_pressed = 0
    try:
        pg = _pg()
        for i in range(10):
            pg.press("tab")
            tabs_pressed += 1
            time.sleep(0.15)
            # Quick OCR check if description is now focused
            try:
                from capabilities.ocr import find_text_on_screen
                coords = find_text_on_screen(description)
                if coords:
                    pg.press("enter")
                    time.sleep(0.2)
                    verification = verify_action(f"clicked {description}")
                    if "error" not in verification.lower() and "failed" not in verification.lower():
                        methods_tried.append(f"Keyboard (Tab {i+1})")
                        return f"Clicked '{description}' via keyboard navigation. Verified: {verification}"
            except Exception:
                pass
        # Restore focus — press Shift+Tab the same number of times to undo tab movement
        for _ in range(tabs_pressed):
            pg.hotkey("shift", "tab")
            time.sleep(0.05)
        methods_tried.append("Keyboard (Tab navigation exhausted, focus restored)")
    except Exception as e:
        # Attempt to restore focus even on error
        try:
            pg = _pg()
            for _ in range(tabs_pressed):
                pg.hotkey("shift", "tab")
                time.sleep(0.05)
        except Exception:
            pass
        logger.debug("Keyboard fallback failed: %s", e)
        methods_tried.append(f"Keyboard ({e})")

    return f"Couldn't find '{description}' on screen after trying: {', '.join(methods_tried)}."


# ── Shared helpers for verification, watching, and dragging ───────────────────

def _screenshot_b64() -> tuple:
    """Capture screen, compress, return (b64_data, mime). No screen dims needed."""
    png = "/tmp/iris_verify_tmp.png"
    jpg = "/tmp/iris_verify_tmp.jpg"
    try:
        subprocess.run(["screencapture", "-x", png], check=True, capture_output=True)
        use_path, mime = png, "image/png"
        sips = subprocess.run(
            ["sips", "-Z", "1920", "-s", "format", "jpeg", "-s", "formatOptions", "85",
             png, "--out", jpg],
            capture_output=True,
        )
        if sips.returncode == 0 and os.path.getsize(jpg) > 0:
            use_path, mime = jpg, "image/jpeg"
        with open(use_path, "rb") as f:
            return base64.b64encode(f.read()).decode("utf-8"), mime
    finally:
        for p in (png, jpg):
            try:
                os.remove(p)
            except Exception:
                pass


def _ask_vision(image_data: str, mime: str, prompt: str, max_tokens: int = 200) -> str:
    """Run a vision model query on already-encoded image data. Uses Claude for reliable output."""
    try:
        import anthropic
        client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
        response = client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=max_tokens,
            messages=[{
                "role": "user",
                "content": [
                    {"type": "image", "source": {"type": "base64", "media_type": mime, "data": image_data}},
                    {"type": "text", "text": prompt},
                ],
            }],
        )
        return response.content[0].text.strip()
    except Exception as exc:
        raise TimeoutError(f"Vision model error: {exc}") from exc


def _locate_element(description: str) -> tuple[Optional[int], Optional[int]]:
    """
    Shared locator pipeline for vision-based element finding.

    Strategy:
      1. OCR text-anchor (fast, no API — works for any text-labeled element)
      2. Vision model coordinate guess (API fallback)

    Returns:
        Tuple of (x, y) pixel coordinates, or (None, None) if not found.
    """
    # 1. OCR pre-pass — cheap, deterministic, no API call
    try:
        from capabilities.ocr import find_text_on_screen
        coords = find_text_on_screen(description)
        if coords:
            logger.debug("_locate_element OCR hit for '%s': %s", description, coords)
            return coords
    except Exception as exc:
        logger.debug("_locate_element OCR skipped: %s", exc)

    # 2. Vision model fallback
    try:
        # 1. Capture screen
        subprocess.run(
            ["screencapture", "-x", _SCREENSHOT_PATH],
            check=True, capture_output=True,
        )

        # 2. Compress to JPEG
        use_path, mime = _SCREENSHOT_PATH, "image/png"
        sips = subprocess.run(
            ["sips", "-Z", "1920", "-s", "format", "jpeg",
             "-s", "formatOptions", "85", _SCREENSHOT_PATH, "--out", _SCREENSHOT_JPG],
            capture_output=True,
        )
        if sips.returncode == 0 and os.path.getsize(_SCREENSHOT_JPG) > 0:
            use_path, mime = _SCREENSHOT_JPG, "image/jpeg"

        # 3. Get screen dimensions
        screen_w, screen_h = _logical_size()

        # 4. Ask vision model for coordinates
        with open(use_path, "rb") as f:
            image_data = base64.b64encode(f.read()).decode("utf-8")

        prompt = (
            f'Find "{description}" on this screen and return the CENTER of the clickable area. '
            f'Screen logical resolution: {screen_w}x{screen_h} pts. '
            'For a list row or email row, return the horizontal CENTER of the row (x ≈ 0.5), not the left edge. '
            'For a button, return its center. For a text field, return its center. '
            'Return ONLY a JSON object: {"x": 0.0, "y": 0.0} '
            "where x and y are fractions of screen width/height (0.0 to 1.0). "
            'If not found, return {"x": null, "y": null}'
        )
        raw = _ask_vision(image_data, mime, prompt, max_tokens=60)

        if not raw or not raw.strip():
            logger.warning("_locate_element: vision model returned empty response for '%s'", description)
            return None, None

        # Strip markdown fences
        if "```" in raw:
            raw = raw.split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
        coords = json.loads(raw.strip())

        xf = coords.get("x")
        yf = coords.get("y")
        if xf is None or yf is None:
            return None, None

        # Convert fractions to pixels
        px = int(float(xf) * screen_w)
        py = int(float(yf) * screen_h)
        return px, py

    except TimeoutError:
        logger.warning("_locate_element timeout for '%s'", description)
        return None, None
    except Exception as exc:
        logger.warning("_locate_element error for '%s': %s", description, exc)
        return None, None
    finally:
        for p in (_SCREENSHOT_PATH, _SCREENSHOT_JPG):
            try:
                os.remove(p)
            except Exception:
                pass


def verify_action(expected_outcome: str) -> str:
    """
    Take a screenshot and describe whether the expected outcome occurred.
    Call this after any action to confirm what happened on screen.
    Automatically detects success, errors, and 2FA prompts.
    """
    try:
        image_data, mime = _screenshot_b64()
        prompt = (
            f'I just performed an action. Expected result: "{expected_outcome}". '
            "What does the screen show right now? Did it work? "
            "Be concise (1-2 sentences). Mention any error message, 2FA prompt, or success state you see."
        )
        return _ask_vision(image_data, mime, prompt, max_tokens=150)
    except Exception as exc:
        logger.warning("verify_action error: %s", exc)
        return "Couldn't verify the action — screen capture failed."


def watch_screen(condition: str, interval: float = 2.0, max_checks: int = 10) -> str:
    """
    Poll the screen every `interval` seconds until `condition` is true or
    `max_checks` is reached. Returns a plain-English status string.
    """
    import time
    for attempt in range(1, max_checks + 1):
        try:
            image_data, mime = _screenshot_b64()
            prompt = (
                f'Is this condition currently visible or true on screen: "{condition}"? '
                'Reply with ONLY valid JSON (no markdown): '
                '{"met": true, "description": "brief state"} or '
                '{"met": false, "description": "brief state"}'
            )
            raw = _ask_vision(image_data, mime, prompt, max_tokens=80)
            if "```" in raw:
                raw = raw.split("```")[1]
                if raw.startswith("json"):
                    raw = raw[4:]
            result = json.loads(raw.strip())
            if result.get("met"):
                desc = result.get("description", "")
                return f"Condition met (check {attempt}/{max_checks}): {desc}"
        except Exception as exc:
            logger.warning("watch_screen check %d error: %s", attempt, exc)
        if attempt < max_checks:
            time.sleep(interval)
    return f"Condition not met after {max_checks} checks ({int(max_checks * interval)}s)."


def drag_element(from_description: str, to_description: str) -> str:
    """
    Find two UI elements and drag from one to the other.
    Uses the shared locator pipeline for vision-based element finding.
    """
    try:
        sx, sy = _locate_element(from_description)
        if sx is None or sy is None:
            return f"Couldn't find '{from_description}' on screen."

        dx, dy = _locate_element(to_description)
        if dx is None or dy is None:
            return f"Couldn't find '{to_description}' on screen."

        pg = _pg()
        pg.moveTo(sx, sy, duration=0.3)
        pg.dragTo(dx, dy, duration=0.6, button="left")
        return f"Dragged '{from_description}' to '{to_description}'."
    except Exception as exc:
        if _is_perm_error(exc):
            return _PERM_ERROR
        return f"Drag failed: {exc}"


def click_by_accessibility(app_name: str, element_description: str) -> str:
    """
    Click a UI element via AppleScript System Events (Accessibility API).
    Fallback for apps that block PyAutoGUI mouse simulation — works at the
    application-logic level rather than simulating raw hardware input.
    """
    script = f'''
tell application "System Events"
    tell process "{app_name}"
        try
            click button "{element_description}" of window 1
            return "clicked"
        end try
        try
            click UI element "{element_description}" of window 1
            return "clicked"
        end try
        try
            set allBtns to every button of window 1
            repeat with btn in allBtns
                if name of btn contains "{element_description}" then
                    click btn
                    return "clicked"
                end if
            end repeat
        end try
        return "not found"
    end tell
end tell'''
    try:
        result = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True, text=True, timeout=5,
        )
        output = (result.stdout + result.stderr).strip()
        if "clicked" in output:
            return f"Clicked '{element_description}' in {app_name} via Accessibility API."
        return (
            f"Couldn't find '{element_description}' in {app_name} via Accessibility API. "
            "Try click_element instead."
        )
    except Exception as exc:
        return f"Accessibility click failed: {exc}"
