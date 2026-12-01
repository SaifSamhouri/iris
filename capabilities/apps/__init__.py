"""
App adapters — app-specific control strategies for high-value surfaces.

Each adapter uses the strongest available method for its app:
  Chrome   → JavaScript / DOM
  Finder   → AppleScript
  Settings → AppleScript / Accessibility
  Messages → AppleScript / Accessibility

Dispatch:
  from capabilities.apps import get_adapter
  adapter = get_adapter("Google Chrome")
  result = adapter.run("click_text", text="Compose")
"""

from __future__ import annotations
from typing import Optional


def get_adapter(app_name: str):
    """Return the best adapter for the given app name, or None."""
    name = (app_name or "").lower()
    if "chrome" in name:
        from capabilities.apps.chrome_adapter import ChromeAdapter
        return ChromeAdapter()
    if "finder" in name:
        from capabilities.apps.finder_adapter import FinderAdapter
        return FinderAdapter()
    if "system settings" in name or "system preferences" in name:
        from capabilities.apps.settings_adapter import SettingsAdapter
        return SettingsAdapter()
    if "messages" in name or "mail" in name:
        from capabilities.apps.messages_adapter import MessagesAdapter
        return MessagesAdapter(app_name)
    if "word" in name or "microsoft word" in name or "docs" in name:
        from capabilities.apps.docs_adapter import DocsAdapter
        return DocsAdapter(app_name)
    return None
