"""
Finder adapter — AppleScript-first file management for macOS Finder.

Uses AppleScript for reliable file/folder operations instead of
pixel-level mouse clicks.
"""

import os
import subprocess
import logging
from typing import Optional

logger = logging.getLogger("iris.apps.finder")


def _apple_str(value: str) -> str:
    return (value or "").replace("\\", "\\\\").replace('"', '\\"')


def _as(script: str, timeout: int = 8) -> str:
    """Run an AppleScript and return stdout."""
    try:
        r = subprocess.run(["osascript", "-e", script],
                           capture_output=True, text=True, timeout=timeout)
        return r.stdout.strip() if r.returncode == 0 else f"error: {r.stderr.strip()}"
    except Exception as exc:
        return f"error: {exc}"


class FinderAdapter:
    """App-specific control adapter for Finder."""

    # ── Navigation ────────────────────────────────────────────────────────────

    def navigate(self, path: str) -> str:
        """Open a specific folder path in Finder."""
        expanded = _apple_str(os.path.expanduser(path))
        script = f'''
tell application "Finder"
    activate
    open POSIX file "{expanded}"
end tell'''
        result = _as(script)
        if "error" in result:
            return f"Could not open '{path}': {result}"
        return f"Opened '{path}' in Finder."

    def get_current_directory(self) -> str:
        """Return the path of the currently open Finder window."""
        script = '''
tell application "Finder"
    if (count of windows) = 0 then return "no_window"
    return POSIX path of (target of front window as alias)
end tell'''
        return _as(script)

    # ── Item operations ───────────────────────────────────────────────────────

    def open_item(self, name: str) -> str:
        """Open (double-click) a file or folder by name in the frontmost Finder window."""
        safe_name = _apple_str(name)
        script = f'''
tell application "Finder"
    tell front window
        set theItems to every item whose name is "{safe_name}"
        if (count of theItems) > 0 then
            open (item 1 of theItems)
            return "opened"
        end if
        set theItems to every item whose name contains "{safe_name}"
        if (count of theItems) > 0 then
            open (item 1 of theItems)
            return "opened"
        end if
        return "not_found"
    end tell
end tell'''
        result = _as(script)
        if result == "opened":
            return f"Opened '{name}'."
        return f"Could not find '{name}' in the current Finder window."

    def select_item(self, name: str) -> str:
        """Select (single-click) a file or folder by name."""
        safe_name = _apple_str(name)
        script = f'''
tell application "Finder"
    tell front window
        set theItems to every item whose name contains "{safe_name}"
        if (count of theItems) > 0 then
            select (item 1 of theItems)
            return "selected"
        end if
        return "not_found"
    end tell
end tell'''
        result = _as(script)
        if result == "selected":
            return f"Selected '{name}'."
        return f"Could not find '{name}' in the current Finder window."

    def reveal_item(self, path: str) -> str:
        """Reveal and select a file/folder at a full path."""
        expanded = _apple_str(os.path.expanduser(path))
        script = f'''
tell application "Finder"
    activate
    reveal POSIX file "{expanded}"
end tell'''
        result = _as(script)
        if "error" in result:
            return f"Could not reveal '{path}': {result}"
        return f"Revealed '{path}' in Finder."

    def move_to_trash(self, name: str) -> str:
        """Move a named item in the frontmost window to trash."""
        safe_name = _apple_str(name)
        script = f'''
tell application "Finder"
    tell front window
        set theItems to every item whose name contains "{safe_name}"
        if (count of theItems) > 0 then
            move (item 1 of theItems) to trash
            return "trashed"
        end if
        return "not_found"
    end tell
end tell'''
        result = _as(script)
        if result == "trashed":
            return f"Moved '{name}' to trash."
        return f"Could not find '{name}' in the current Finder window."

    def new_folder(self, name: str) -> str:
        """Create a new folder with the given name in the frontmost window."""
        safe_name = _apple_str(name)
        script = f'''
tell application "Finder"
    tell front window
        set newFolder to make new folder with properties {{name:"{safe_name}"}}
        return "created"
    end tell
end tell'''
        result = _as(script)
        if result == "created":
            return f"Created folder '{name}'."
        return f"Could not create folder '{name}': {result}"

    def duplicate_item(self, name: str) -> str:
        """Duplicate a named item in the frontmost window."""
        safe_name = _apple_str(name)
        script = f'''
tell application "Finder"
    tell front window
        set theItems to every item whose name contains "{safe_name}"
        if (count of theItems) > 0 then
            duplicate (item 1 of theItems)
            return "duplicated"
        end if
        return "not_found"
    end tell
end tell'''
        result = _as(script)
        if result == "duplicated":
            return f"Duplicated '{name}'."
        return f"Could not find '{name}' to duplicate."

    # ── Search ────────────────────────────────────────────────────────────────

    def search(self, query: str) -> str:
        """Trigger a Spotlight search within Finder (Cmd+F)."""
        safe_query = _apple_str(query)
        script = f'''
tell application "Finder"
    activate
end tell
tell application "System Events"
    keystroke "f" using command down
    delay 0.4
    keystroke "{safe_query}"
end tell'''
        _as(script)
        return f"Searching Finder for '{query}'."

    def list_items(self) -> str:
        """List files and folders in the frontmost Finder window."""
        script = '''
tell application "Finder"
    if (count of windows) = 0 then return "no_window"
    set itemNames to name of every item of front window
    set output to ""
    repeat with n in itemNames
        set output to output & n & linefeed
    end repeat
    return output
end tell'''
        return _as(script)

    # ── Unified runner ────────────────────────────────────────────────────────

    def run(self, action: str, **kwargs) -> str:
        dispatch = {
            "navigate": self.navigate,
            "get_current_directory": self.get_current_directory,
            "open_item": self.open_item,
            "select_item": self.select_item,
            "reveal_item": self.reveal_item,
            "move_to_trash": self.move_to_trash,
            "new_folder": self.new_folder,
            "duplicate_item": self.duplicate_item,
            "search": self.search,
            "list_items": self.list_items,
        }
        fn = dispatch.get(action)
        if not fn:
            return f"FinderAdapter: unknown action '{action}'"
        try:
            return str(fn(**kwargs))
        except Exception as exc:
            return f"FinderAdapter.{action} error: {exc}"
