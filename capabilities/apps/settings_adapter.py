"""
System Settings adapter — AppleScript + Accessibility control for macOS System Settings.

Uses AppleScript to open specific panes directly (faster and more reliable
than searching through the UI) and AX APIs for toggling switches.
"""

import subprocess
import time
import logging
from typing import Optional

logger = logging.getLogger("iris.apps.settings")


def _apple_str(value: str) -> str:
    return (value or "").replace("\\", "\\\\").replace('"', '\\"')


def _as(script: str, timeout: int = 10) -> str:
    """Run an AppleScript and return stdout."""
    try:
        r = subprocess.run(["osascript", "-e", script],
                           capture_output=True, text=True, timeout=timeout)
        return r.stdout.strip() if r.returncode == 0 else f"error: {r.stderr.strip()}"
    except Exception as exc:
        return f"error: {exc}"


# Known pane anchor IDs for macOS System Settings (Ventura/Sonoma)
_PANE_ANCHORS = {
    # Accessibility
    "accessibility": "com.apple.Accessibility-Settings.extension",
    # Appearance
    "appearance": "com.apple.Appearance-Settings.extension",
    # Battery
    "battery": "com.apple.Battery-Settings.extension",
    # Bluetooth
    "bluetooth": "com.apple.BluetoothSettings",
    # Date & Time
    "date & time": "com.apple.Date-Time-Settings.extension",
    "date and time": "com.apple.Date-Time-Settings.extension",
    # Desktop & Screensaver
    "desktop": "com.apple.Desktop-Settings.extension",
    "screensaver": "com.apple.Desktop-Settings.extension",
    # Displays
    "displays": "com.apple.Displays-Settings.extension",
    "display": "com.apple.Displays-Settings.extension",
    # Do Not Disturb / Focus
    "focus": "com.apple.Focus-Settings.extension",
    "do not disturb": "com.apple.Focus-Settings.extension",
    # General
    "general": "com.apple.SystemPreferences.GeneralPane",
    # Internet Accounts
    "internet accounts": "com.apple.Internet-Accounts-Settings.extension",
    # Keyboard
    "keyboard": "com.apple.Keyboard-Settings.extension",
    # Language & Region
    "language": "com.apple.Localization-Settings.extension",
    "region": "com.apple.Localization-Settings.extension",
    # Mouse
    "mouse": "com.apple.Mouse-Settings.extension",
    # Network
    "network": "com.apple.Network-Settings.extension",
    "wifi": "com.apple.Network-Settings.extension",
    # Notifications
    "notifications": "com.apple.Notifications-Settings.extension",
    "notification": "com.apple.Notifications-Settings.extension",
    # Privacy & Security
    "privacy": "com.apple.settings.PrivacySecurity.extension",
    "security": "com.apple.settings.PrivacySecurity.extension",
    # Screen Time
    "screen time": "com.apple.Screen-Time-Settings.extension",
    # Sharing
    "sharing": "com.apple.Sharing-Settings.extension",
    # Software Update
    "software update": "com.apple.Software-Update-Settings.extension",
    "updates": "com.apple.Software-Update-Settings.extension",
    # Sound
    "sound": "com.apple.Sound-Settings.extension",
    # Spotlight
    "spotlight": "com.apple.Spotlight-Settings.extension",
    # Trackpad
    "trackpad": "com.apple.Trackpad-Settings.extension",
    # Users & Groups
    "users": "com.apple.Users-Groups-Settings.extension",
    "accounts": "com.apple.Users-Groups-Settings.extension",
    # Wallpaper
    "wallpaper": "com.apple.Wallpaper-Settings.extension",
}


class SettingsAdapter:
    """App-specific control adapter for macOS System Settings."""

    # ── Navigation ────────────────────────────────────────────────────────────

    def open_pane(self, pane_name: str) -> str:
        """
        Open a specific System Settings pane directly.
        Uses URL scheme for Ventura+, falls back to AX search.
        """
        key = pane_name.lower().strip()
        anchor = _PANE_ANCHORS.get(key)

        if anchor:
            # Direct URL scheme — most reliable on Ventura/Sonoma
            script = f'''
tell application "System Settings"
    activate
    set the current pane to pane id "{anchor}"
end tell'''
            result = _as(script)
            if "error" not in result:
                return f"Opened '{pane_name}' in System Settings."

        # Fallback: open System Settings and use search
        return self.search(pane_name)

    def search(self, query: str) -> str:
        """Use the System Settings search bar to find a setting."""
        safe_query = _apple_str(query)
        script = f'''
tell application "System Settings"
    activate
end tell
delay 0.5
tell application "System Events"
    tell process "System Settings"
        keystroke "f" using command down
        delay 0.3
        keystroke "{safe_query}"
    end tell
end tell'''
        _as(script)
        time.sleep(0.5)
        return f"Searched for '{query}' in System Settings."

    # ── Switch / toggle interaction ───────────────────────────────────────────

    def toggle_switch(self, label: str) -> str:
        """
        Toggle a named switch in System Settings via Accessibility API.
        Finds the checkbox or toggle with a matching accessibility description.
        """
        safe_label = _apple_str(label)
        script = f'''
tell application "System Events"
    tell process "System Settings"
        set theWindows to every window
        repeat with w in theWindows
            try
                set el to first checkbox of w whose (description of it contains "{safe_label}" or name of it contains "{safe_label}")
                click el
                return "toggled"
            end try
            try
                set el to first UI element of w whose (description of it contains "{safe_label}" or name of it contains "{safe_label}")
                click el
                return "toggled"
            end try
        end repeat
        return "not_found"
    end tell
end tell'''
        result = _as(script)
        if result == "toggled":
            return f"Toggled '{label}'."
        # Fallback: OCR-based click
        try:
            from capabilities.ocr import find_text_on_screen
            import pyautogui
            coords = find_text_on_screen(label)
            if coords:
                pyautogui.click(*coords)
                return f"Clicked '{label}' via OCR."
        except Exception:
            pass
        return f"Could not find switch '{label}' in System Settings."

    def get_switch_state(self, label: str) -> Optional[bool]:
        """Return True if a named switch is on, False if off, None if not found."""
        safe_label = _apple_str(label)
        script = f'''
tell application "System Events"
    tell process "System Settings"
        repeat with w in every window
            try
                set el to first checkbox of w whose (description of it contains "{safe_label}" or name of it contains "{safe_label}")
                return value of el as string
            end try
        end repeat
        return "not_found"
    end tell
end tell'''
        result = _as(script)
        if result == "1":
            return True
        if result == "0":
            return False
        return None

    # ── Unified runner ────────────────────────────────────────────────────────

    def run(self, action: str, **kwargs) -> str:
        dispatch = {
            "open_pane": self.open_pane,
            "search": self.search,
            "toggle_switch": self.toggle_switch,
            "get_switch_state": self.get_switch_state,
        }
        fn = dispatch.get(action)
        if not fn:
            return f"SettingsAdapter: unknown action '{action}'"
        try:
            return str(fn(**kwargs))
        except Exception as exc:
            return f"SettingsAdapter.{action} error: {exc}"
