"""
Chrome adapter — JS-first control for Google Chrome.

Prefers JavaScript DOM operations over pixel clicking for all interactions.
Falls back to Accessibility / vision only when JS is unavailable.
"""

import json
import subprocess
import time
import logging
from typing import Optional

logger = logging.getLogger("iris.apps.chrome")


def _apple_str(value: str) -> str:
    return (value or "").replace("\\", "\\\\").replace('"', '\\"')


def _js_str(value: str) -> str:
    return json.dumps(value or "")


def _js(script: str, timeout: int = 8) -> str:
    """Run JavaScript in the frontmost Chrome tab via AppleScript."""
    safe = script.replace('"', '\\"').replace("\n", " ")
    applescript = f'''
tell application "Google Chrome"
    tell active tab of front window
        execute javascript "{safe}"
    end tell
end tell'''
    try:
        r = subprocess.run(["osascript", "-e", applescript],
                           capture_output=True, text=True, timeout=timeout)
        return r.stdout.strip() if r.returncode == 0 else ""
    except Exception as exc:
        logger.warning("chrome JS error: %s", exc)
        return ""


class ChromeAdapter:
    """App-specific control adapter for Google Chrome."""

    # ── State ─────────────────────────────────────────────────────────────────

    def get_state(self) -> dict:
        """Return current tab URL, title, and DOM ready state."""
        script = """
(function(){
  return JSON.stringify({
    url: window.location.href,
    title: document.title,
    ready: document.readyState
  });
})()"""
        raw = _js(script)
        try:
            import json
            return json.loads(raw)
        except Exception:
            return {"url": "", "title": "", "ready": "unknown"}

    def get_url(self) -> str:
        return _js("window.location.href")

    def get_title(self) -> str:
        return _js("document.title")

    # ── Navigation ────────────────────────────────────────────────────────────

    def navigate(self, url: str, wait: bool = True) -> str:
        """Navigate to a URL and optionally wait for the page to load."""
        safe_url = _apple_str(url)
        applescript = f'''
tell application "Google Chrome"
    set URL of active tab of front window to "{safe_url}"
end tell'''
        r = subprocess.run(["osascript", "-e", applescript],
                           capture_output=True, text=True, timeout=8)
        if r.returncode != 0:
            return f"Navigation failed: {r.stderr.strip()}"
        if wait:
            self.wait_for_load()
        return f"Navigated to {url}."

    def wait_for_load(self, timeout: int = 10) -> bool:
        """Wait until document.readyState is 'complete'."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            state = _js("document.readyState")
            if state == "complete":
                return True
            time.sleep(0.4)
        return False

    def go_back(self) -> str:
        _js("history.back()")
        return "Navigated back."

    def go_forward(self) -> str:
        _js("history.forward()")
        return "Navigated forward."

    def reload(self) -> str:
        _js("location.reload()")
        return "Reloaded page."

    # ── Interaction ───────────────────────────────────────────────────────────

    def click_text(self, text: str) -> str:
        """
        Click the first visible element whose text content matches `text`.
        Tries exact match first, then case-insensitive substring.
        More reliable than CSS selectors for user-facing buttons and links.
        """
        text_lit = _js_str(text)
        script = f"""
(function(){{
  var target = {text_lit}.toLowerCase();
  var candidates = Array.from(
    document.querySelectorAll('a,button,[role="button"],[role="link"],input[type="submit"],input[type="button"]')
  );
  // Exact match first
  for (var el of candidates) {{
    if ((el.textContent || el.value || el.innerText || "").trim().toLowerCase() === target) {{
      el.click(); return "clicked:" + (el.textContent || el.value || "").trim().slice(0,40);
    }}
  }}
  // Substring match
  for (var el of candidates) {{
    if ((el.textContent || el.value || el.innerText || "").toLowerCase().includes(target)) {{
      el.click(); return "clicked:" + (el.textContent || el.value || "").trim().slice(0,40);
    }}
  }}
  return "not_found";
}})()"""
        result = _js(script)
        if result.startswith("clicked:"):
            return f"Clicked '{result[8:]}'."
        # Fallback: try OCR + pyautogui click
        try:
            from capabilities.ocr import find_text_on_screen
            import pyautogui
            coords = find_text_on_screen(text)
            if coords:
                pyautogui.click(*coords)
                return f"Clicked '{text}' via OCR."
        except Exception:
            pass
        return f"Could not find '{text}' on page."

    def fill_input(self, selector: str, value: str) -> str:
        """Fill an input field by CSS selector."""
        selector_lit = _js_str(selector)
        value_lit = _js_str(value)
        script = f"""
(function(){{
  var el = document.querySelector({selector_lit});
  if (!el) return "not_found";
  el.focus();
  el.value = {value_lit};
  el.dispatchEvent(new Event('input', {{bubbles:true}}));
  el.dispatchEvent(new Event('change', {{bubbles:true}}));
  return "filled";
}})()"""
        result = _js(script)
        return f"Filled '{selector}'." if result == "filled" else f"Field '{selector}' not found."

    def fill_input_by_placeholder(self, placeholder: str, value: str) -> str:
        """Fill an input by its placeholder text — useful when selector is unknown."""
        placeholder_lit = _js_str(placeholder)
        value_lit = _js_str(value)
        script = f"""
(function(){{
  var ph = {placeholder_lit}.toLowerCase();
  var inputs = Array.from(document.querySelectorAll('input,textarea'));
  for (var el of inputs) {{
    if ((el.placeholder || "").toLowerCase().includes(ph) ||
        (el.getAttribute('aria-label') || "").toLowerCase().includes(ph) ||
        (el.name || "").toLowerCase().includes(ph)) {{
      el.focus();
      el.value = {value_lit};
      el.dispatchEvent(new Event('input', {{bubbles:true}}));
      el.dispatchEvent(new Event('change', {{bubbles:true}}));
      return "filled:" + (el.placeholder || el.name || "");
    }}
  }}
  return "not_found";
}})()"""
        result = _js(script)
        return f"Filled input." if result.startswith("filled:") else f"Input with placeholder '{placeholder}' not found."

    def submit_focused_form(self) -> str:
        """Submit the form containing the currently focused element."""
        script = """
(function(){
  var el = document.activeElement;
  if (el && el.form) { el.form.submit(); return "submitted"; }
  var btn = document.querySelector('button[type="submit"],input[type="submit"]');
  if (btn) { btn.click(); return "clicked_submit"; }
  return "no_form";
})()"""
        result = _js(script)
        if result in ("submitted", "clicked_submit"):
            return "Submitted form."
        return "No active form found — try pressing Enter."

    def get_page_text(self, max_chars: int = 3000) -> str:
        """Get the visible text content of the current page."""
        raw = _js("document.body ? document.body.innerText : ''")
        return raw[:max_chars] if raw else ""

    def find_text_on_page(self, query: str) -> bool:
        """Return True if `query` text is visible anywhere on the page."""
        query_lit = _js_str(query)
        script = f"""
(function(){{
  var q = {query_lit}.toLowerCase();
  return (document.body ? document.body.innerText : "").toLowerCase().includes(q) ? "found" : "not_found";
}})()"""
        return _js(script) == "found"

    # ── Unified runner ────────────────────────────────────────────────────────

    def run(self, action: str, **kwargs) -> str:
        dispatch = {
            "get_state": self.get_state,
            "get_url": self.get_url,
            "get_title": self.get_title,
            "navigate": self.navigate,
            "wait_for_load": self.wait_for_load,
            "go_back": self.go_back,
            "go_forward": self.go_forward,
            "reload": self.reload,
            "click_text": self.click_text,
            "fill_input": self.fill_input,
            "fill_input_by_placeholder": self.fill_input_by_placeholder,
            "submit_focused_form": self.submit_focused_form,
            "get_page_text": self.get_page_text,
            "find_text_on_page": self.find_text_on_page,
        }
        fn = dispatch.get(action)
        if not fn:
            return f"ChromeAdapter: unknown action '{action}'"
        try:
            result = fn(**kwargs)
            return str(result)
        except Exception as exc:
            return f"ChromeAdapter.{action} error: {exc}"
