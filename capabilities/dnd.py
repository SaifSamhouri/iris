import subprocess

from capabilities.timers import pomodoro_action


_focus_mode_active = False


def enable_focus_mode():
    """Enable DND via Focus API."""
    global _focus_mode_active
    subprocess.Popen(
        ["open", "shortcuts://run-shortcut?name=DND%20On"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    _focus_mode_active = True
    return "Do Not Disturb enabled, sir."


def disable_focus_mode():
    """Disable DND via Focus API."""
    global _focus_mode_active
    subprocess.Popen(
        ["open", "shortcuts://run-shortcut?name=DND%20Off"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    _focus_mode_active = False
    return "Do Not Disturb disabled, sir."


def full_focus_mode(minutes=25):
    """DND + dim light + pomodoro timer."""
    enable_focus_mode()
    from homekit_control import homekit_action

    homekit_action("dim the lights")
    pomodoro_result = pomodoro_action(f"start a {minutes} minute focus session")
    return f"Full focus mode on. {pomodoro_result} Notifications silenced and lights dimmed."


DND_KEYWORDS = [
    "do not disturb",
    "dnd",
    "d&d",
    "d & d",
    "focus mode",
    "silence notifications",
    "quiet mode",
    "deep work",
    "don't disturb",
    "focus session on",
    "turn off notifications",
    "disable notifications",
]


def dnd_action(user_message):
    msg = user_message.lower()
    if not any(kw in msg for kw in DND_KEYWORDS):
        return None

    if any(w in msg for w in ["off", "disable", "end", "stop", "cancel"]):
        return disable_focus_mode()

    if any(w in msg for w in ["full", "deep", "complete", "everything"]):
        import re as _re

        match = _re.search(r"(\d+)\s*(?:minute|min)", msg)
        minutes = int(match.group(1)) if match else 25
        return full_focus_mode(minutes)

    return enable_focus_mode()
