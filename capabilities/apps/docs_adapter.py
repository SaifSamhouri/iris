"""
Docs adapter — control for Microsoft Word and Google Docs.

Uses AppleScript for Word and JavaScript for Google Docs.
Provides common document editing operations.
"""

import subprocess
import logging
import json

logger = logging.getLogger("iris.apps.docs")


def _apple_str(value: str) -> str:
    return (value or "").replace("\\", "\\\\").replace('"', '\\"')


def _js_str(value: str) -> str:
    return json.dumps(value or "")


def _as(script: str, timeout: int = 10) -> str:
    """Run an AppleScript and return stdout."""
    try:
        r = subprocess.run(["osascript", "-e", script],
                           capture_output=True, text=True, timeout=timeout)
        return r.stdout.strip() if r.returncode == 0 else f"error: {r.stderr.strip()}"
    except Exception as exc:
        return f"error: {exc}"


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
        logger.warning("docs JS error: %s", exc)
        return ""


class DocsAdapter:
    """App-specific control adapter for Microsoft Word and Google Docs."""

    def __init__(self, app_name: str = "Microsoft Word"):
        self.app = "Google Docs" if "docs" in app_name.lower() or "chrome" in app_name.lower() else "Microsoft Word"

    # ── Word operations ───────────────────────────────────────────────────────────

    def word_get_document_text(self) -> str:
        """Get all text from the active Word document."""
        script = '''
tell application "Microsoft Word"
    if (count of documents) > 0 then
        return content of text of active document
    else
        return "no_document"
    end if
end tell'''
        result = _as(script)
        if result == "no_document":
            return "No Word document is open."
        if "error" in result.lower():
            return f"Could not read document: {result}"
        return result[:5000] if result else "Document is empty."

    def word_type_text(self, text: str) -> str:
        """Type text at the current cursor position in Word."""
        safe_text = _apple_str(text)
        script = f'''
tell application "Microsoft Word"
    if (count of documents) > 0 then
        tell selection
            type text "{safe_text}"
        end tell
        return "typed"
    else
        return "no_document"
    end if
end tell'''
        result = _as(script)
        if result == "typed":
            return f"Typed text in Word."
        return f"Could not type in Word: {result}"

    def word_insert_paragraph(self) -> str:
        """Insert a paragraph break in Word."""
        script = '''
tell application "Microsoft Word"
    if (count of documents) > 0 then
        tell selection
            type return
        end tell
        return "inserted"
    else
        return "no_document"
    end if
end tell'''
        result = _as(script)
        if result == "inserted":
            return "Inserted paragraph break."
        return f"Could not insert paragraph: {result}"

    def word_select_all(self) -> str:
        """Select all text in the active Word document."""
        script = '''
tell application "Microsoft Word"
    if (count of documents) > 0 then
        tell active document
            select content of text object
        end tell
        return "selected"
    else
        return "no_document"
    end if
end tell'''
        result = _as(script)
        if result == "selected":
            return "Selected all text."
        return f"Could not select all: {result}"

    def word_bold_selection(self) -> str:
        """Toggle bold on the selected text in Word."""
        script = '''
tell application "Microsoft Word"
    if (count of documents) > 0 then
        tell selection
            set bold of font object of it to not bold of font object of it
        end tell
        return "toggled"
    else
        return "no_document"
    end if
end tell'''
        result = _as(script)
        if result == "toggled":
            return "Toggled bold."
        return f"Could not toggle bold: {result}"

    def word_save_document(self) -> str:
        """Save the active Word document."""
        script = '''
tell application "Microsoft Word"
    if (count of documents) > 0 then
        save active document
        return "saved"
    else
        return "no_document"
    end if
end tell'''
        result = _as(script)
        if result == "saved":
            return "Saved document."
        return f"Could not save: {result}"

    # ── Google Docs operations ────────────────────────────────────────────────────
    # NOTE: All DOM reads use the .kix-* editor classes — DocumentApp is a
    # server-side Google Apps Script API and is NOT available in Chrome's JS context.

    def docs_get_document_text(self) -> str:
        """Get visible text from the active Google Docs tab via DOM."""
        script = """
(function(){
  var editor = document.querySelector('.kix-appview-editor');
  if (!editor) return '';
  return editor.innerText || editor.textContent || '';
})()"""
        result = _js(script)
        if not result:
            return "Could not read Google Docs document (is a Google Doc open in Chrome?)."
        return result[:5000]

    def docs_type_text(self, text: str) -> str:
        """Type text at the cursor in Google Docs via keyboard simulation."""
        import pyautogui as pg
        import time
        # Focus the editor, then type
        editor_focused = _js("""
(function(){
  var editor = document.querySelector('.kix-appview-editor');
  if (editor) { editor.click(); return 'focused'; }
  return '';
})()""")
        if not editor_focused:
            return "Could not focus Google Docs editor."
        time.sleep(0.15)
        pg.typewrite(text, interval=0.03)
        return "Typed text in Google Docs."

    def docs_insert_paragraph(self) -> str:
        """Insert a paragraph break in Google Docs via Return key."""
        import pyautogui as pg
        pg.press("return")
        return "Inserted paragraph break."

    def docs_select_all(self) -> str:
        """Select all text in Google Docs via Cmd+A."""
        import pyautogui as pg
        pg.hotkey("command", "a")
        return "Selected all text."

    def docs_bold_selection(self) -> str:
        """Toggle bold on the selected text in Google Docs via Cmd+B."""
        import pyautogui as pg
        pg.hotkey("command", "b")
        return "Toggled bold."

    # ── Unified runner ────────────────────────────────────────────────────────

    def run(self, action: str, **kwargs) -> str:
        dispatch = {
            # Word
            "word_get_text": self.word_get_document_text,
            "word_type": self.word_type_text,
            "word_paragraph": self.word_insert_paragraph,
            "word_select_all": self.word_select_all,
            "word_bold": self.word_bold_selection,
            "word_save": self.word_save_document,
            # Google Docs
            "docs_get_text": self.docs_get_document_text,
            "docs_type": self.docs_type_text,
            "docs_paragraph": self.docs_insert_paragraph,
            "docs_select_all": self.docs_select_all,
            "docs_bold": self.docs_bold_selection,
        }
        fn = dispatch.get(action)
        if not fn:
            return f"DocsAdapter: unknown action '{action}'"
        try:
            result = fn(**kwargs)
            return str(result)
        except Exception as exc:
            return f"DocsAdapter.{action} error: {exc}"
