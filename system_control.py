"""Compatibility layer for legacy imports.

All capability implementations live in capabilities/*.py.
"""

from capabilities.screen import SCREEN_AUTO_TRIGGERS, screen_action
from capabilities.timers import pomodoro_action, timer_action
from capabilities.email import email_action
from capabilities.files import file_search_action
from capabilities.execution import execution_action
from capabilities.git_tools import git_action
from capabilities.dnd import dnd_action
from capabilities.system_monitor import system_action
from capabilities.browser import browser_action
from capabilities.messages import imessage_action, start_smart_reply_monitor

__all__ = [
    "SCREEN_AUTO_TRIGGERS",
    "screen_action",
    "pomodoro_action",
    "timer_action",
    "email_action",
    "file_search_action",
    "execution_action",
    "git_action",
    "dnd_action",
    "system_action",
    "browser_action",
    "imessage_action",
    "start_smart_reply_monitor",
]

_compat_exports = set(__all__)
for _name in list(globals()):
    if _name in _compat_exports or _name.startswith("__"):
        continue
    del globals()[_name]
